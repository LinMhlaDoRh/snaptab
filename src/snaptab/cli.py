"""Token-efficient CLI client for snaptab."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from snaptab import __version__
from snaptab.config import (
    DEFAULT_ATTACH_PORT,
    DEFAULT_BRIDGE_HTTP_PORT,
    DEFAULT_BRIDGE_WS_PORT,
    DEFAULT_DESKTOP_PORT,
    DEFAULT_PORT,
    DEFAULT_PROFILE,
    EXTENSION_DIR,
    discover_cdp_url,
    get_auth_token,
)
from snaptab.reach import (
    REACH_CHANNELS,
    format_reach_compact,
    is_reach_installed,
    run_reach,
)


def _dump_json(obj: Any) -> str:
    """Deterministic, key-sorted, compact JSON serializer for KV-cache prefix stability."""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _post(
    port: int,
    op: str,
    params: dict[str, Any],
    timeout: float = 60.0,
    browser: str | None = None,
) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}/"
    eff_params = dict(params)
    env_approval = os.environ.get("SNAPTAB_APPROVAL_TOKEN")
    if env_approval and "_approval_token" not in eff_params:
        eff_params["_approval_token"] = env_approval
    payload: dict[str, Any] = {"op": op, "params": eff_params}
    if browser:
        payload["browser"] = browser
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "X-SnapTab-Token": get_auth_token(),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return json.loads(body)
        except Exception:
            return {"ok": False, "error": f"HTTP {exc.code}: {body}"}


def _bridge_status() -> dict[str, Any] | None:
    try:
        res = _post(DEFAULT_BRIDGE_HTTP_PORT, "bridge_status", {}, timeout=1.0)
        return res if res.get("ok") else None
    except Exception:
        return None


def _ensure_bridge() -> dict[str, Any] | None:
    st = _bridge_status()
    if st:
        return st

    cmd = [
        sys.executable,
        "-m",
        "snaptab.bridge",
        "--http-port",
        str(DEFAULT_BRIDGE_HTTP_PORT),
        "--ws-port",
        str(DEFAULT_BRIDGE_WS_PORT),
    ]
    log_dir = Path.home() / ".snaptab"
    from snaptab.win_security import spawn_detached_daemon

    spawn_detached_daemon(cmd, log_dir / "bridge.log")
    deadline = time.monotonic() + 6.0
    while time.monotonic() < deadline:
        st = _bridge_status()
        if st:
            return st
        time.sleep(0.2)
    return None


def _is_running(port: int) -> dict[str, Any] | None:
    try:
        res = _post(port, "ping", {}, timeout=1.5)
        return res if res.get("ok") else None
    except Exception:
        return None


def _desktop_status() -> dict[str, Any] | None:
    try:
        res = _post(DEFAULT_DESKTOP_PORT, "ping", {}, timeout=0.6)
        return res if res.get("ok") else None
    except Exception:
        return None


def _ensure_desktop_daemon() -> bool:
    """Auto-start the warm Windows UIA desktop daemon so consecutive app calls stay <50 ms."""
    if os.name != "nt" or os.environ.get("SNAPTAB_DESKTOP_DIRECT") == "1":
        return False
    if _desktop_status():
        return True
    try:
        from snaptab.win_security import spawn_detached_daemon

        log_path = Path.home() / ".snaptab" / "desktop-daemon.log"
        spawn_detached_daemon(
            [sys.executable, "-m", "snaptab.desktop", "--port", str(DEFAULT_DESKTOP_PORT)],
            log_path,
        )
        for _ in range(30):
            time.sleep(0.1)
            if _desktop_status():
                return True
    except Exception:
        return False
    return False


def _desktop_exec(op: str, params: dict[str, Any]) -> dict[str, Any]:
    """Execute a desktop UIA operation via the warm user-session daemon, else direct PlatformAdapter."""
    if _desktop_status() or _ensure_desktop_daemon():
        return _post(DEFAULT_DESKTOP_PORT, op, params, timeout=30.0)
    from snaptab.desktop import get_platform_adapter

    adapter = get_platform_adapter()
    try:
        return adapter.execute(op, params)
    finally:
        adapter.close()


def _print_desktop_result(op: str, res: dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(_dump_json(res))
        return 0 if res.get("ok") else 1
    if not res.get("ok"):
        code = res.get("code")
        prefix = f"ERROR [{code}]: " if code else "ERROR: "
        print(f"{prefix}{res.get('error', 'unknown error')}", file=sys.stderr)
        for c in res.get("candidates") or []:
            ctx = f" [ctx: {c.get('ctx')}]" if c.get("ctx") else ""
            print(f"  @{c.get('zref')} {c.get('role')} \"{c.get('label', '')}\" (score={c.get('score')}){ctx}", file=sys.stderr)
        return 1
    if op == "windows":
        wins = res.get("windows") or []
        print(f"WINDOWS {len(wins)}")
        for w in wins:
            flags = []
            if w.get("hidden"):
                flags.append("tray")
            if w.get("elevated"):
                flags.append("elevated")
            tag = f" [{' '.join(flags)}]" if flags else ""
            print(f"[{w['index']}] {_short_text(w.get('title', ''), 60)} | proc={w.get('proc')} pid={w.get('pid')}{tag}")
        if not wins and os.name == "nt" and not _desktop_status():
            print("Hint: If running inside a sandboxed agent, run `snaptab app autostart` (or `snaptab app daemon`) once in a normal Windows PowerShell window.")
    elif op == "installed":
        clis = res.get("clis") or []
        apps = res.get("apps") or []
        print(f"INSTALLED clis={len(clis)} apps={len(apps)}")
        for c in clis:
            print(f"[cli] {c['name']} — {c.get('desc', '')}")
        for a in apps:
            print(f"[app] {a['name']}")
    elif op == "snap":
        print(_format_snap(res))
    elif op == "foreground_check":
        from snaptab.desktop import format_desktop_compact

        print(format_desktop_compact("foreground_check", res).rstrip("\n"))
    else:
        if "snap" in res:
            print(_format_snap(res["snap"]))
        else:
            summary = {k: v for k, v in res.items() if k != "ok"}
            print("OK" + (f" {json.dumps(summary, ensure_ascii=False)}" if summary else ""))
    return 0


def _ensure_daemon(
    port: int,
    profile: str,
    headed: bool,
    channel: str | None,
    cdp_url: str | None = None,
) -> None:
    running = _is_running(port)
    if running:
        if cdp_url and running.get("cdp_url") != cdp_url:
            try:
                _post(port, "stop", {}, timeout=3.0)
                time.sleep(0.3)
            except Exception:
                pass
        else:
            return

    cmd = [
        sys.executable,
        "-m",
        "snaptab.daemon",
        "--port",
        str(port),
        "--profile",
        profile,
    ]
    if headed:
        cmd.append("--headed")
    if channel:
        cmd.extend(["--channel", channel])
    if cdp_url:
        cmd.extend(["--cdp", cdp_url, "--idle-timeout", "0"])

    log_dir = Path.home() / ".snaptab"
    log_path = log_dir / f"daemon-{port}.log"
    from snaptab.win_security import spawn_detached_daemon

    proc = spawn_detached_daemon(cmd, log_path)

    deadline = time.monotonic() + (65.0 if cdp_url else 20.0)
    while time.monotonic() < deadline:
        if _is_running(port):
            return
        if proc.poll() is not None:
            break
        time.sleep(0.25)

    log_tail = log_path.read_text(encoding="utf-8", errors="replace").strip()[-1000:]
    if cdp_url:
        print(
            f"ERROR: Could not attach to your open browser at {cdp_url}.\n"
            "Make sure remote debugging is enabled:\n"
            "  - Chrome 136+: open chrome://inspect/#remote-debugging and enable 'Allow remote debugging'\n"
            "  - Edge / Brave / Chrome: launch with --remote-debugging-port=9222\n"
            f"Details: {log_tail}",
            file=sys.stderr,
        )
        sys.exit(1)
    raise RuntimeError(f"snaptab daemon failed to start on port {port}.\n{log_tail}")


TAG_SHORT = {"button": "btn", "input": "in", "textarea": "ta", "select": "sel"}


def _short_url(url: str, max_len: int = 70) -> str:
    if not url:
        return ""
    try:
        p = urllib.parse.urlparse(url)
        if p.scheme in ("http", "https"):
            base = f"{p.netloc}{p.path}".rstrip("/")
            if p.query and len(base) < max_len - 8:
                base += "?..."
            return base if len(base) <= max_len else base[: max_len - 1] + "…"
    except Exception:
        pass
    return url if len(url) <= max_len else url[: max_len - 1] + "…"


def _short_text(s: str, max_len: int = 55) -> str:
    s = (s or "").replace("\n", " ").strip()
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


def _format_snap(data: dict[str, Any]) -> str:
    modal_tag = "[modal] " if data.get("modal") else ""
    seq_tag = f" #{data['seq']}" if data.get("seq") is not None else ""
    sid_tag = f" {data['snap_id']}" if data.get("snap_id") else ""
    if data.get("detail") == "minimal":
        hdr = f"{modal_tag}[minimal]{seq_tag}{sid_tag} {_short_text(data.get('title', ''), 55)} | {_short_url(data.get('url', ''), 65)} | total={data.get('total_found', 0)}"
        lines = [hdr]
        for lm in data.get("landmarks", []):
            lines.append(f"- {lm['landmark']}: {lm['links']} links, {lm['buttons']} buttons, {lm['inputs']} inputs")
        if data.get("webmcp"):
            lines.append(f"[webmcp] tools={data.get('webmcp_tools', [])}")
        return "\n".join(lines)
    if data.get("diff"):
        base_tag = f" from #{data['base_seq']}" if data.get("base_seq") is not None else ""
        hdr = f"{modal_tag}DIFF +{data.get('shown', 0)} (unchanged={data.get('unchanged', 0)}{base_tag}){seq_tag}{sid_tag} | {_short_text(data.get('title', ''), 50)} | {_short_url(data.get('url', ''), 60)}"
    else:
        hdr = f"{modal_tag}{_short_text(data.get('title', ''), 55)} | {_short_url(data.get('url', ''), 65)} | {data.get('shown', 0)}/{data.get('total_found', 0)}{seq_tag}{sid_tag}"
    lines = [hdr]
    if data.get("loop_warning"):
        lines.append(str(data["loop_warning"]))
    if data.get("flutter_a11y_enabled"):
        lines.append("[flutter] accessibility tree activated")
    if data.get("webmcp"):
        lines.append(f"[webmcp] tools={data.get('webmcp_tools', [])}")
    for item in data.get("items", []):
        ref = item["ref"]
        tag = TAG_SHORT.get(item["tag"], item["tag"])
        itype = item.get("type")
        kind = f"{tag}[{itype}]" if itype and not (tag == "btn" and itype == "button") else tag
        if item.get("role"):
            kind += f"({item['role']})"
        parts = [f"[{ref}]", kind]
        if item.get("label"):
            parts.append(f'"{item["label"]}"')
        if item.get("placeholder"):
            parts.append(f'ph="{item["placeholder"]}"')
        if item.get("value"):
            parts.append(f'val="{item["value"]}"')
        if "checked" in item:
            parts.append("chk" if item["checked"] else "unchk")
        if item.get("disabled"):
            parts.append("dis")
        if item.get("href"):
            parts.append(f"->{item['href']}")
        if item.get("repeat_count", 0) > 1:
            extra = item["repeat_count"] - 1
            rrefs = ",".join(str(r) for r in (item.get("repeat_refs") or []))
            parts.append(f"(+{extra} more: {rrefs})" if rrefs else f"(+{extra} more)")
        lines.append(" ".join(parts))
    for tb in data.get("toon_blocks", []):
        lines.append(tb)
    for td in data.get("toon_diffs", []):
        lines.append(td)
    removed = data.get("removed") or []
    if removed:
        rem_parts = [f"@{r.get('ref')}" + (f' "{_short_text(str(r.get("label", "")), 24)}"' if r.get("label") else "") for r in removed[:6]]
        extra_rem = f", ... (+{len(removed) - 6} more)" if len(removed) > 6 else ""
        lines.append(f"-removed: {', '.join(rem_parts)}{extra_rem}")
    if data.get("below_viewport", 0) > 0:
        lines.append(f"(+{data['below_viewport']} more controls below; scroll to reveal)")
    return "\n".join(lines)


def _print_result(op: str, res: dict[str, Any], as_json: bool, full_urls: bool = False) -> int:
    if as_json:
        print(_dump_json(res))
        return 0 if res.get("ok") else 1

    if not res.get("ok"):
        if op == "form_fill" and not res.get("error"):
            parts = []
            if res.get("filled_count") is not None:
                parts.append(f"filled={res.get('filled_count')}")
            if res.get("not_found"):
                parts.append("not_found=" + ",".join(str(x) for x in res["not_found"][:8]))
            if res.get("blocked_sensitive"):
                parts.append("blocked=" + ",".join(str((b.get("key") if isinstance(b, dict) else b)) for b in res["blocked_sensitive"][:8]))
            if res.get("mismatches"):
                parts.append("mismatch=" + ",".join(str((m.get("key") if isinstance(m, dict) else m)) for m in res["mismatches"][:8]))
            detail = " ".join(parts) if parts else "form fill failed"
            print(f"ERROR [FORM_FILL]: {detail} | {_short_url(res.get('url', ''), 75)}", file=sys.stderr)
            return 1
        code = res.get("code")
        prefix = f"ERROR [{code}]: " if code else "ERROR: "
        print(f"{prefix}{res.get('error', 'unknown error')}", file=sys.stderr)
        for c in res.get("candidates") or []:
            ctx = f" [ctx: {c.get('ctx')}]" if c.get("ctx") else ""
            print(f"  @{c.get('zref')} {c.get('role')} \"{c.get('label', '')}\" (score={c.get('score')}){ctx}", file=sys.stderr)
        return 1

    if op == "snap":
        print(_format_snap(res))
    elif op in ("open", "go"):
        prefix = "[reused] " if res.get("reused") else ""
        if "snap" in res:
            if prefix:
                print(prefix.strip())
            print(_format_snap(res["snap"]))
        else:
            print(f"{prefix}{_short_text(res.get('title', ''), 60)} | {_short_url(res.get('url', ''), 75)}")
    elif op == "fetch":
        print(f"FETCH {res.get('status', '')} | {res.get('content_type', '')} | {_short_url(res.get('url', ''), 70)}")
        print("---")
        print(res.get("body", ""))
    elif op == "text":
        from snaptab.cache import check_or_store
        from snaptab.security import sanitize_untrusted_text, spotlight_untrusted

        raw_txt, _ = sanitize_untrusted_text(str(res.get("text") or ""))
        sel_key = str(res.get("_selector") or "")
        cached = check_or_store(
            f"text:{res.get('url', '')}:{sel_key}",
            raw_txt,
            max_chars=max(len(raw_txt), 3500),
            allow_dedup=not full_urls,
        )
        print(f"{_short_text(res.get('title', ''), 60)} | {_short_url(res.get('url', ''), 75)}")
        print("---")
        body_out = cached["text"]
        if not cached.get("unchanged"):
            body_out = spotlight_untrusted(body_out, url=str(res.get("url") or ""))
        print(body_out)
    elif op == "grep":
        print(
            f"GREP {res.get('matches_shown', 0)}/{res.get('total_matches', 0)} "
            f"(lines={res.get('total_lines', 0)}) | {_short_text(res.get('title', ''), 50)} | {_short_url(res.get('url', ''), 60)}"
        )
        for line in res.get("lines", []):
            print(line)
    elif op == "form_fill":
        rev_tag = f" revealed={res.get('newly_revealed')}" if res.get("newly_revealed") else ""
        print(
            f"OK filled={res.get('filled_count', 0)} submitted={res.get('submitted', False)}{rev_tag} "
            f"| {_short_url(res.get('url', ''), 75)}"
        )
        if "snap" in res:
            print(_format_snap(res["snap"]))
    elif op == "replay":
        tag = "HEALED" if res.get("healed") else "OK"
        sel = str(res.get("healed_selector") or res.get("selector_used") or "")
        sel_tag = f" [{_short_text(sel, 40)}]" if sel else ""
        print(f"{tag} replay{sel_tag} | {_short_text(res.get('title', ''), 50)} | {_short_url(res.get('url', ''), 75)}")
        if "snap" in res:
            print(_format_snap(res["snap"]))
    elif op == "find":
        print(
            f"FOUND \"{_short_text(str(res.get('label', '')), 50)}\" score={res.get('score')} "
            f"margin={res.get('margin')} -> {res.get('selector', '')}"
        )
    elif op == "dismiss_cookies":
        state = "dismissed=true" if res.get("dismissed") else "dismissed=false"
        cache_tag = " cached" if res.get("from_cache") else ""
        lbl = f" \"{_short_text(str(res.get('label', '')), 40)}\"" if res.get("label") else ""
        print(f"{state}{cache_tag}{lbl} | {_short_url(res.get('url', ''), 75)}")
    elif op == "forms":
        print(f"FORMS {res.get('shown', 0)} field(s) | {_short_text(res.get('title', ''), 50)} | {_short_url(res.get('url', ''), 60)}")
        for f in res.get("fields", []):
            kind = f"{TAG_SHORT.get(f['tag'], f['tag'])}"
            if f.get("type"):
                kind += f"[{f['type']}]"
            parts = [f"[{f['ref']}]", kind]
            if f.get("name"):
                parts.append(f"name={f['name']}")
            if f.get("label"):
                parts.append(f'"{f["label"]}"')
            elif f.get("placeholder"):
                parts.append(f'ph="{f["placeholder"]}"')
            if f.get("required"):
                parts.append("req")
            if "checked" in f:
                parts.append("chk" if f["checked"] else "unchk")
            elif f.get("value"):
                parts.append(f'val="{f["value"]}"')
            if f.get("options"):
                opts = ",".join(f"{o['value']}:{o['text']}" for o in f["options"][:8])
                parts.append(f"opts=[{opts}]")
            print(" ".join(parts))
    elif op == "tables":
        print(f"TABLES {res.get('shown', 0)} | {_short_text(res.get('title', ''), 50)} | {_short_url(res.get('url', ''), 60)}")
        for t in res.get("tables", []):
            print(f"-- Table {t['index']} ({t['total_rows']} rows) --")
            for row in t.get("rows", []):
                print(" | ".join(row))
    elif op == "tabs":
        active = res.get("active", 0)
        for t in res.get("tabs", []):
            mark = "*" if t["index"] == active else " "
            title = t["title"] if full_urls else _short_text(t["title"], 50)
            url = t["url"] if full_urls else _short_url(t["url"], 65)
            print(f"{mark} [{t['index']}] {title} | {url}")
    elif op == "eval":
        val = res.get("result")
        if isinstance(val, (dict, list)):
            print(json.dumps(val, ensure_ascii=False))
        else:
            print(val)
    elif op == "run":
        last = res.get("last", {})
        print(f"Done ({res.get('steps_completed', 0)} steps).")
        if "items" in last:
            print(_format_snap(last))
        elif "lines" in last:
            _print_result("grep", {"ok": True, **last}, False, full_urls=full_urls)
        elif "fields" in last:
            _print_result("forms", {"ok": True, **last}, False, full_urls=full_urls)
        elif "tables" in last:
            _print_result("tables", {"ok": True, **last}, False, full_urls=full_urls)
        elif "text" in last:
            print(f"{_short_text(last.get('title', ''), 60)} | {_short_url(last.get('url', ''), 75)}")
            print("---")
            print(last.get("text", ""))
        elif "result" in last:
            val = last.get("result")
            print(json.dumps(val, ensure_ascii=False) if isinstance(val, (dict, list)) else val)
        else:
            if last.get("url"):
                print(f"{_short_text(last.get('title', ''), 60)} | {_short_url(last.get('url', ''), 75)}")
    elif op == "status":
        print(
            f"RUNNING port={res.get('port')} profile={res.get('profile')} "
            f"channel={res.get('channel')} headed={res.get('headed')} "
            f"tabs={res.get('tabs')} url={_short_url(res.get('url', ''), 60)}"
        )
    else:
        if "snap" in res:
            print(_format_snap(res["snap"]))
        else:
            summary = {k: v for k, v in res.items() if k != "ok"}
            if "url" in summary and not full_urls:
                summary["url"] = _short_url(str(summary["url"]), 75)
            print("OK" + (f" {json.dumps(summary, ensure_ascii=False)}" if summary else ""))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="snaptab",
        description="Near-zero-token live & headless browser controller for AI agents.",
    )
    p.add_argument("-V", "--version", action="version", version=f"snaptab {__version__}")
    p.add_argument("--port", type=int, default=None, help=f"Daemon port (default: {DEFAULT_PORT}, or {DEFAULT_ATTACH_PORT} with --attach)")
    p.add_argument("--profile", default=DEFAULT_PROFILE, help="Browser profile name (default: default)")
    p.add_argument("--headed", action="store_true", help="Launch visible browser window (when starting daemon)")
    p.add_argument("--channel", default=None, help="Browser channel: chrome, msedge, or omit for auto")
    p.add_argument("--attach", action="store_true", help="Attach to your already-open Chrome/Edge/Brave browser via SnapTab Bridge")
    p.add_argument("--browser", dest="attach_browser", default=None, choices=["chrome", "edge", "msedge", "brave"], help="Which open browser to attach to when multiple are open (auto-detects if omitted)")
    p.add_argument("--cdp", default=None, help="Explicit CDP URL (e.g. http://127.0.0.1:9222); implies --attach")
    p.add_argument("--json", action="store_true", dest="as_json", help="Output raw JSON")

    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("open", help="Navigate to a URL")
    sp.add_argument("url")
    sp.add_argument("--snap", action="store_true", help="Also return compact interactive snapshot")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--wait-until", default="domcontentloaded", choices=["domcontentloaded", "load", "networkidle"])

    sp = sub.add_parser("go", help="Smart Tab-First router: reuse matching open Chrome/Edge/Brave tab or open a new tab")
    sp.add_argument("target", help="URL or open-tab keyword")
    sp.add_argument("--snap", action="store_true", help="Also return compact interactive snapshot")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--keep", action="store_true", help="Protect the target tab from future same-site reuse")
    sp.add_argument("--new-tab", action="store_true", dest="new_tab", help="Force a genuinely new tab (skip exact and same-site reuse)")

    sp = sub.add_parser("fetch", help="Authenticated in-tab fetch() reusing the active tab's cookies/session")
    sp.add_argument("url", help="Relative or absolute URL to fetch from inside the active tab")
    sp.add_argument("--method", default="GET")
    sp.add_argument("--header", action="append", default=[], help="Extra header 'Key: Value'")
    sp.add_argument("--body", default=None, help="Request body string/JSON")
    sp.add_argument("--max-chars", type=int, default=3500)

    sp = sub.add_parser("snap", help="List visible interactive elements with @ref IDs")
    sp.add_argument("--detail", default="summary", choices=["minimal", "summary", "full"], help="Progressive disclosure level (minimal landmarks, summary refs, or full)")
    sp.add_argument("--limit", type=int, default=50)
    sp.add_argument("--selector", default=None)
    sp.add_argument("--viewport-only", action="store_true")
    sp.add_argument("--all", action="store_true", help="Disable modal auto-scoping, TOON card folding, and repeated-item collapsing")
    sp.add_argument("--diff", action="store_true", help="Return only added/changed elements since last snap")
    sp.add_argument("--since", type=int, default=None, help="Compute lossless delta against a specific snapshot sequence ID (#seq)")
    sp.add_argument("--hrefs", action="store_true", help="Include link href URLs (omitted by default to save tokens)")
    sp.add_argument("--match", default=None, help="Filter elements by case-insensitive substring or regex")
    sp.add_argument("--only", default=None, choices=["inputs", "buttons", "links"], help="Filter element category")

    sp = sub.add_parser("text", help="Extract clean readable page text (auto-dedups unchanged reads)")
    sp.add_argument("--max-chars", type=int, default=3500)
    sp.add_argument("--selector", default=None)
    sp.add_argument("--full", action="store_true", help="Bypass cross-call UNCHANGED dedup cache")

    sp = sub.add_parser("grep", help="Search page text in-browser and return only matching lines")
    sp.add_argument("pattern", help="Substring or regex pattern")
    sp.add_argument("--context", type=int, default=0, help="Lines of surrounding context")
    sp.add_argument("--max-matches", type=int, default=20)
    sp.add_argument("--selector", default=None)

    sp = sub.add_parser("forms", help="Extract visible form fields with @ref IDs and options")
    sp.add_argument("--all", action="store_true", help="Disable modal auto-scoping")

    sp = sub.add_parser("tables", help="Extract visible HTML tables in compact rows")
    sp.add_argument("--max-tables", type=int, default=5)
    sp.add_argument("--max-rows", type=int, default=30)

    sp = sub.add_parser("click", help="Click element by @ref number or CSS/text= selector")
    sp.add_argument("target")
    sp.add_argument("--wait-ms", type=int, default=0)
    sp.add_argument("--settle", action="store_true", help="Wait for DOM mutations to settle (150ms idle) instead of fixed sleep")
    sp.add_argument("--diff", action="store_true", help="Return only changed elements after clicking")
    sp.add_argument("--snap", action="store_true", help="Return full compact snap after clicking")
    sp.add_argument("--cache-as", default=None, help="Record durable selectors under this intent name for 0-token `snaptab replay`")

    sp = sub.add_parser("hover", help="Hover over element by @ref number or selector")
    sp.add_argument("target")

    sp = sub.add_parser("fill", help="Fill an input/editor by @ref number or selector")
    sp.add_argument("target")
    sp.add_argument("text")
    sp.add_argument("--submit", action="store_true", help="Press Enter after filling")
    sp.add_argument("--settle", action="store_true", help="Wait for DOM mutations to settle after filling")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")
    sp.add_argument("--cache-as", default=None, help="Record durable selectors under this intent name for 0-token `snaptab replay`")

    sp = sub.add_parser("type", help="Type text keystroke-by-keystroke into a target or focused element")
    sp.add_argument("target", nargs="?", default=None, help="@ref or selector (omit to type into focused element)")
    sp.add_argument("text")
    sp.add_argument("--delay-ms", type=int, default=20)
    sp.add_argument("--clear", action="store_true", help="Select-all and clear before typing")
    sp.add_argument("--submit", action="store_true", help="Press Enter after typing")
    sp.add_argument("--settle", action="store_true")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")
    sp.add_argument("--cache-as", default=None, help="Record durable selectors under this intent name for 0-token `snaptab replay`")

    sub.add_parser("back", help="Navigate back in tab history")
    sub.add_parser("forward", help="Navigate forward in tab history")
    sub.add_parser("reload", help="Reload active tab")

    sp = sub.add_parser("press", help="Press a keyboard key (e.g. Enter, Escape, Tab)")
    sp.add_argument("key")
    sp.add_argument("--target", default=None)
    sp.add_argument("--settle", action="store_true")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")
    sp.add_argument("--cache-as", default=None, help="Record durable selectors under this intent name for 0-token `snaptab replay`")

    sp = sub.add_parser("select", help="Select dropdown option by value")
    sp.add_argument("target")
    sp.add_argument("value")
    sp.add_argument("--settle", action="store_true")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")
    sp.add_argument("--cache-as", default=None, help="Record durable selectors under this intent name for 0-token `snaptab replay`")

    sp = sub.add_parser("scroll", help="Scroll page")
    sp.add_argument("direction", nargs="?", default="down", choices=["down", "up", "top", "bottom"])
    sp.add_argument("--px", type=int, default=800)

    sp = sub.add_parser("wait", help="Wait for selector or milliseconds")
    sp.add_argument("--ms", type=int, default=1000)
    sp.add_argument("--selector", default=None)

    sp = sub.add_parser("assert", help="Deterministic post-condition assertion with bounded polling")
    sp.add_argument("--url-contains", default=None)
    sp.add_argument("--text-contains", default=None)
    sp.add_argument("--exists", default=None, help="@ref or CSS selector that must exist")
    sp.add_argument("--timeout-ms", type=int, default=5000)
    sp.add_argument("--poll-ms", type=int, default=200)

    sp = sub.add_parser("eval", help="Evaluate JavaScript expression on page")
    sp.add_argument("js")

    sp = sub.add_parser("upload", help="Upload a local file to a web <input type=file> (CSP-safe, no Windows file picker needed)")
    sp.add_argument("path", help="Local file path to upload")
    sp.add_argument("--target", default=None, help="Optional @ref or CSS selector for a specific <input type=file>")

    sp = sub.add_parser("run", help="Run multiple steps in a single command (JSON array)")
    sp.add_argument("--steps", default=None, help="JSON list of step objects (or read from stdin if omitted)")
    sp.add_argument("--file", default=None, help="Path to JSON file containing steps")

    sp = sub.add_parser("macro", help="Save and replay zero-token reusable workflows")
    macro_sub = sp.add_subparsers(dest="macro_cmd", required=True)
    msp = macro_sub.add_parser("save", help="Save a reusable macro")
    msp.add_argument("name")
    msp.add_argument("--steps", default=None, help="JSON list of steps (or read from stdin)")
    msp.add_argument("--file", default=None, help="Path to JSON file containing steps")
    msp.add_argument("--desc", default="", help="Short description")
    msp = macro_sub.add_parser("run", help="Execute a saved macro")
    msp.add_argument("name")
    msp.add_argument("--var", action="append", default=[], help="Variable substitution key=value")
    macro_sub.add_parser("list", help="List saved macros")
    msp = macro_sub.add_parser("show", help="Show macro steps")
    msp.add_argument("name")
    msp = macro_sub.add_parser("delete", help="Delete a saved macro")
    msp.add_argument("name")

    sp = sub.add_parser("setup", help="Install extension, global skills, and start bridge")
    sp.add_argument("--open", action="store_true", dest="open_folder", help="Open the unpacked extension folder in File Explorer / Finder")

    sp = sub.add_parser("tabs", help="List open tabs (compact URLs by default)")
    sp.add_argument("--full", action="store_true", help="Show full untruncated tab titles and URLs")

    sp = sub.add_parser("tab", help="Switch active tab by index or title/URL keyword")
    sp.add_argument("index")
    sp.add_argument("--snap", action="store_true", help="Also return compact interactive snapshot of the switched tab")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--keep", action="store_true", help="Protect this tab from future same-site reuse")

    sp = sub.add_parser("newtab", help="Open a new tab")
    sp.add_argument("url", nargs="?", default=None)

    sp = sub.add_parser("closetab", help="Close active or indexed tab")
    sp.add_argument("index", nargs="?", type=int, default=None)

    sp = sub.add_parser("screenshot", help="Save a screenshot to disk (not printed inline)")
    sp.add_argument("path")
    sp.add_argument("--full-page", action="store_true")

    sub.add_parser("status", help="Check daemon status")
    sub.add_parser("stop", help="Stop background browser daemon")

    # Unified Native Web & Platform Reach commands
    sp = sub.add_parser("read", help="Smart zero-browser read (GitHub/YouTube/HN/Wiki/ArXiv/SO/V2EX/Web) with live-browser fallback")
    sp.add_argument("url")
    sp.add_argument("--max-chars", type=int, default=3500)
    sp.add_argument("--grep", default=None, help="Filter output to matching lines only")
    sp.add_argument("--context", type=int, default=0, help="Lines of context around --grep matches")
    sp.add_argument("--subtitles", action="store_true", help="Include deduplicated YouTube transcript/captions")
    sp.add_argument("--full", action="store_true", help="Bypass cross-call UNCHANGED dedup cache")
    sp.add_argument("--browser", action="store_true", help="Force live browser rendering instead of zero-browser reader")

    sp = sub.add_parser("search", help="Zero-key web or platform search (github, youtube, hn, wiki, arxiv, so, reddit, or web)")
    sp.add_argument("query_parts", nargs="+", help="[channel] <query>")
    sp.add_argument("--limit", type=int, default=5)
    sp.add_argument("--max-chars", type=int, default=3500)

    sp = sub.add_parser("reach", help="Pass any command directly to optional agent-reach CLI with compact output")
    sp.add_argument("reach_args", nargs=argparse.REMAINDER)
    sp.add_argument("--max-chars", type=int, default=3500)

    # Native Windows UI Automation (UIA) Desktop & Installed App Control
    sp = sub.add_parser("app", help="Zero-screenshot Windows desktop & installed app control via UI Automation")
    app_sub = sp.add_subparsers(dest="app_cmd", required=True)
    app_sub.add_parser("windows", aliases=["list"], help="List open desktop windows")
    app_sub.add_parser("foreground", help="Inspect foreground window and auto-snapshot OS dialogs (@dN)")
    asp = app_sub.add_parser("installed", help="Discover installed desktop apps and direct 0-token CLI tools")
    asp.add_argument("--match", default=None, help="Filter by name substring")
    asp.add_argument("--limit", type=int, default=40)
    asp = app_sub.add_parser("snap", help="Snapshot interactive controls of a desktop window with @ref IDs")
    asp.add_argument("window", nargs="?", default=None, help="Window title, process name, or PID (default: focused window)")
    asp.add_argument("--limit", type=int, default=50)
    asp.add_argument("--only", default=None, choices=["buttons", "inputs", "menus"])
    asp.add_argument("--match", default=None)
    asp.add_argument("--all", action="store_true", help="Disable repeated-item collapsing")
    asp.add_argument("--diff", action="store_true", help="Return only changed controls since last snap")
    asp = app_sub.add_parser("click", help="Invoke/click a desktop control by @ref or name (no mouse needed for UIA controls)")
    asp.add_argument("target")
    asp.add_argument("--window", default=None)
    asp.add_argument("--diff", action="store_true")
    asp.add_argument("--snap", action="store_true")
    asp = app_sub.add_parser("fill", help="Set text on a desktop input control by @ref or name")
    asp.add_argument("target")
    asp.add_argument("text")
    asp.add_argument("--window", default=None)
    asp.add_argument("--submit", action="store_true")
    asp.add_argument("--diff", action="store_true")
    asp.add_argument("--snap", action="store_true")
    asp = app_sub.add_parser("keys", help="Send keyboard shortcuts (e.g. Ctrl+S, Alt+F4, Enter) to a window")
    asp.add_argument("keys")
    asp.add_argument("--window", default=None)
    asp = app_sub.add_parser("focus", help="Bring a desktop window to the foreground")
    asp.add_argument("window")
    asp = app_sub.add_parser("launch", help="Launch an installed desktop app or executable")
    asp.add_argument("target")
    asp = app_sub.add_parser("close", help="Gracefully close a desktop window")
    asp.add_argument("window")
    asp = app_sub.add_parser("daemon", help="Run user-session Windows UIA desktop daemon on 127.0.0.1:19227")
    asp.add_argument("--elevated", action="store_true", help="Launch daemon elevated via Windows UAC prompt to control Administrator apps")
    asp = app_sub.add_parser("autostart", help="Install or remove Windows Startup shortcut for `snaptab app daemon`")
    asp.add_argument("--remove", action="store_true", help="Remove the Startup shortcut")
    app_sub.add_parser("status", help="Check Windows UIA desktop daemon status")
    app_sub.add_parser("stop", help="Stop Windows UIA desktop daemon")
    asp = app_sub.add_parser("clipboard-secret", help="Copy a secret to Windows clipboard excluded from Win+V history and Cloud Clipboard")
    asp.add_argument("text")

    sp = sub.add_parser("shadow-apis", help="List captured zero-DOM Shadow API (JSON/GraphQL) recipes")
    sp.add_argument("--domain", default=None, help="Filter recipes by domain substring")
    sp = sub.add_parser("shadow-replay", help="Replay a captured Shadow API recipe directly over HTTP (0-DOM)")
    sp.add_argument("key", help="Recipe key, URL, or GraphQL operationName")
    sp.add_argument("--body", default=None, help="Optional POST/GraphQL request body override")
    sp = sub.add_parser("vision-crop", help="Capture a <=1280px cropped screenshot of a canvas/element with zero-vision text recovery")
    sp.add_argument("--selector", default="canvas", help="CSS selector or @ref to crop (default: canvas)")
    sp.add_argument("--path", default=None, help="Output PNG path")
    sp.add_argument("--max-edge", type=int, default=1280, help="Maximum edge size in pixels (default: 1280)")

    sp = sub.add_parser("replay", help="0-token warm replay of a cached action intent with automatic self-healing")
    sp.add_argument("intent", help="Cached intent name (recorded via --cache-as)")
    sp.add_argument("--text", default=None, help="Override text for cached fill/type actions")
    sp.add_argument("--value", default=None, help="Override value for cached select actions")
    sp.add_argument("--fallback", default=None, help="Optional fallback selector if cached selectors drifted")
    sp.add_argument("--submit", action="store_true", help="Press Enter after fill/type")
    sp.add_argument("--settle", action="store_true")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")

    sp = sub.add_parser("cache", help="Inspect or clear the automatic self-healing action cache")
    cache_sub = sp.add_subparsers(dest="cache_cmd", required=True)
    csp = cache_sub.add_parser("list", help="List cached action intents")
    csp.add_argument("--match", default=None, help="Filter by URL or intent substring")
    csp = cache_sub.add_parser("clear", help="Clear all or one cached action intent")
    csp.add_argument("--intent", default=None, help="Clear only this intent name")

    sub.add_parser("dismiss-cookies", help="Dismiss visible cookie/consent banner and cache winning selector per domain")

    sp = sub.add_parser("form-fill", help="IBM 3270 block-mode whole-form fill with live read-back verification")
    sp.add_argument("values", help="JSON object mapping field names/labels/@refs to values")
    sp.add_argument("--submit", action="store_true", help="Submit form after verified read-back")
    sp.add_argument("--allow-sensitive", action="store_true", help="Explicitly allow filling sensitive/password/CVC fields")
    sp.add_argument("--settle", action="store_true")
    sp.add_argument("--diff", action="store_true")
    sp.add_argument("--snap", action="store_true")

    sp = sub.add_parser("find", help="Zero-snap natural target resolution with fail-closed ambiguity gate")
    sp.add_argument("query", help="Natural query, e.g. 'btn:Run Search' or 'Sign In'")
    sp.add_argument("--min-score", type=float, default=0.78)
    sp.add_argument("--min-margin", type=float, default=0.15)

    sp = sub.add_parser("eval-proc", help="In-tab Code Mode: run/cache parameterized JS procedures by SHA hash")
    sp.add_argument("name", help="Procedure name or cached SHA hash")
    sp.add_argument("--js", default=None, help="JS arrow function source '(args) => ...' (only needed on first call)")
    sp.add_argument("--args", dest="proc_args", default=None, help="JSON argument passed to procedure")

    sub.add_parser("doctor", help="Show unified status of browser bridge, desktop UIA, native web, and optional agent-reach")
    sub.add_parser("mcp", help="Run the minimal 5-tool MCP server over stdio (<2,000 schema tokens)")

    return p


def _parse_steps_input(steps_str: str | None, file_path: str | None) -> list[dict[str, Any]]:
    if file_path:
        raw = Path(file_path).read_text(encoding="utf-8")
    elif steps_str:
        raw = steps_str
    else:
        raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(
            f"ERROR: Invalid JSON for steps ({exc}). On Windows PowerShell, pipe JSON via stdin instead of single-quoted args.",
            file=sys.stderr,
        )
        sys.exit(1)
    if not isinstance(data, list):
        print("ERROR: steps must be a JSON list.", file=sys.stderr)
        sys.exit(1)
    return data


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = build_parser()
    args = parser.parse_args()

    is_attach = bool(args.attach or args.cdp or args.attach_browser)
    port = args.port if args.port is not None else (DEFAULT_ATTACH_PORT if is_attach else DEFAULT_PORT)
    cdp_url: str | None = None

    def _resolve_cdp() -> str | None:
        nonlocal cdp_url
        if not is_attach:
            return None
        if cdp_url is None:
            cdp_url = discover_cdp_url(args.cdp, browser=args.attach_browser)
        return cdp_url

    if args.cmd == "status":
        if is_attach and not args.cdp:
            bst = _ensure_bridge()
            if bst and not bst.get("connected"):
                for _ in range(12):
                    time.sleep(0.25)
                    bst = _bridge_status() or bst
                    if bst.get("connected"):
                        break
            if bst and bst.get("connected"):
                if args.as_json:
                    print(json.dumps(bst, ensure_ascii=False))
                else:
                    print(f"CONNECTED (EXTENSION BRIDGE) browsers={bst.get('browsers')} http={DEFAULT_BRIDGE_HTTP_PORT} ws={DEFAULT_BRIDGE_WS_PORT}")
                sys.exit(0)
            if bst:
                if args.as_json:
                    print(json.dumps(bst, ensure_ascii=False))
                else:
                    print(f"LISTENING (EXTENSION BRIDGE) browsers=[] http={DEFAULT_BRIDGE_HTTP_PORT} ws={DEFAULT_BRIDGE_WS_PORT}")
                sys.exit(0)
        res = _is_running(port)
        if not res:
            if args.as_json:
                print(json.dumps({"ok": False, "running": False, "port": port, "attach": is_attach}))
            else:
                mode = "ATTACHED" if is_attach else "STANDALONE"
                print(f"STOPPED ({mode}) port={port}")
            sys.exit(0)
        res["port"] = port
        sys.exit(_print_result("status", res, args.as_json))

    if args.cmd == "stop":
        stopped: list[str] = []
        if is_attach and not args.cdp and _bridge_status():
            res_b = _post(DEFAULT_BRIDGE_HTTP_PORT, "stop", {}, timeout=5.0)
            if res_b.get("ok"):
                stopped.append("extension-bridge")
        if _is_running(port):
            res_d = _post(port, "stop", {}, timeout=5.0)
            if res_d.get("ok"):
                stopped.append(f"daemon:{port}")
        if not stopped:
            if args.as_json:
                print(json.dumps({"ok": True, "stopped": [], "message": "Already stopped."}))
            else:
                print("Already stopped.")
            sys.exit(0)
        if args.as_json:
            print(json.dumps({"ok": True, "stopped": stopped}))
        else:
            print(f"OK stopped: {', '.join(stopped)}")
        sys.exit(0)

    if args.cmd == "setup":
        from snaptab.setup_cmd import run_setup

        res = run_setup(ensure_bridge_fn=_ensure_bridge, open_folder=bool(args.open_folder))
        br = res.get("bridge") or {}
        if br.get("connected"):
            for bname in br.get("browsers") or []:
                try:
                    _post(DEFAULT_BRIDGE_HTTP_PORT, "reload_extension", {}, timeout=1.5, browser=bname)
                except Exception:
                    pass
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            ec = res.get("extension_check") or {}
            print("snaptab setup complete.")
            print(f"Extension folder: {res['extension_dir']} ({ec.get('name', 'SnapTab Bridge')} v{ec.get('version', '')})")
            print(f"Skills installed: {len(res['skills'])}")
            br = res.get("bridge") or {}
            if br.get("connected"):
                print(f"Extension bridge: CONNECTED browsers={br.get('browsers')}")
            else:
                print(f"Extension bridge: LISTENING ws://127.0.0.1:{DEFAULT_BRIDGE_WS_PORT}")
                print("Next (one-time in Chrome/Edge/Brave):")
                print("  1. Open chrome://extensions (or edge://extensions / brave://extensions)")
                print("  2. Turn ON 'Developer mode' (top-right)")
                print(f"  3. Click 'Load unpacked' -> paste this EXACT path into the Folder box: {res['extension_dir']}")
                print("  4. Remove any older conflicting bridge extension on port 19226 if present.")
        sys.exit(0 if res.get("ok") else 1)

    if args.cmd == "cache":
        from snaptab.action_cache import clear_cached_actions, list_cached_actions

        if args.cache_cmd == "list":
            items = list_cached_actions(match=args.match)
            if args.as_json:
                print(json.dumps({"ok": True, "count": len(items), "actions": items}, ensure_ascii=False))
            elif not items:
                print("No cached actions.")
            else:
                for it in items:
                    sels = ", ".join((it.get("selectors") or [])[:2])
                    print(f"- {it['intent']} [{it['op']}] @ {it['url_pattern']} (hits={it.get('hits', 0)}, heals={it.get('heals', 0)}) -> {sels}")
            sys.exit(0)
        if args.cache_cmd == "clear":
            removed = clear_cached_actions(intent=args.intent)
            if args.as_json:
                print(json.dumps({"ok": True, "removed": removed}))
            else:
                print(f"OK cleared {removed} cached action(s).")
            sys.exit(0)

    if args.cmd == "macro" and args.macro_cmd != "run":
        from snaptab.macros import delete_macro, list_macros, load_macro, save_macro

        if args.macro_cmd == "save":
            steps = _parse_steps_input(args.steps, args.file)
            try:
                path = save_macro(args.name, steps, description=args.desc)
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                sys.exit(1)
            if args.as_json:
                print(json.dumps({"ok": True, "name": args.name, "path": str(path), "steps": len(steps)}))
            else:
                print(f"OK saved macro '{args.name}' ({len(steps)} steps) -> {path}")
            sys.exit(0)
        if args.macro_cmd == "list":
            items = list_macros()
            if args.as_json:
                print(json.dumps({"ok": True, "macros": items}, ensure_ascii=False))
            elif not items:
                print("No saved macros.")
            else:
                for m in items:
                    desc = f" — {m['description']}" if m.get("description") else ""
                    print(f"- {m['name']} ({m['steps']} steps){desc}")
            sys.exit(0)
        if args.macro_cmd == "show":
            try:
                data = load_macro(args.name)
            except (FileNotFoundError, ValueError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                sys.exit(1)
            print(json.dumps(data, indent=2, ensure_ascii=False))
            sys.exit(0)
        if args.macro_cmd == "delete":
            try:
                removed = delete_macro(args.name)
            except ValueError as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                sys.exit(1)
            if args.as_json:
                print(json.dumps({"ok": removed, "name": args.name}))
            else:
                print(f"OK deleted '{args.name}'" if removed else f"Macro '{args.name}' not found.")
            sys.exit(0 if removed else 1)

    if args.cmd == "app":
        acmd = args.app_cmd
        if acmd == "daemon":
            if getattr(args, "elevated", False) and os.name == "nt":
                import ctypes

                rc = ctypes.windll.shell32.ShellExecuteW(
                    None,
                    "runas",
                    sys.executable,
                    "-m snaptab.cli app daemon",
                    None,
                    1,
                )
                if rc <= 32:
                    print("ERROR: UAC elevation was cancelled or failed.", file=sys.stderr)
                    sys.exit(1)
                print(f"OK launched elevated desktop UIA daemon on 127.0.0.1:{DEFAULT_DESKTOP_PORT}")
                sys.exit(0)
            from snaptab.desktop import run_desktop_daemon

            run_desktop_daemon(port=DEFAULT_DESKTOP_PORT)
            sys.exit(0)
        if acmd == "autostart":
            from snaptab.desktop import configure_autostart

            res = configure_autostart(remove=bool(args.remove))
            sys.exit(_print_desktop_result("autostart", res, args.as_json))
        if acmd == "status":
            dst = _desktop_status()
            if args.as_json:
                print(json.dumps({"ok": True, "daemon_running": bool(dst), "port": DEFAULT_DESKTOP_PORT}))
            elif dst:
                print(f"RUNNING (DESKTOP UIA DAEMON) port={DEFAULT_DESKTOP_PORT}")
            else:
                print(f"DIRECT MODE (no daemon on port {DEFAULT_DESKTOP_PORT}; run `snaptab app daemon` for user-session bridge)")
            sys.exit(0)
        if acmd == "stop":
            if _desktop_status():
                res = _post(DEFAULT_DESKTOP_PORT, "stop", {}, timeout=5.0)
                sys.exit(_print_desktop_result("stop", res, args.as_json))
            print("Already stopped.")
            sys.exit(0)

        op_name = "windows" if acmd in ("windows", "list") else acmd
        d_params: dict[str, Any] = {}
        if op_name == "installed":
            d_params = {"match": args.match, "limit": args.limit}
        elif op_name == "snap":
            d_params = {"window": args.window, "limit": args.limit, "only": args.only, "match": args.match, "all": args.all, "diff": args.diff}
        elif op_name == "click":
            d_params = {"target": args.target, "window": args.window, "diff": args.diff, "snap": args.snap}
        elif op_name == "fill":
            d_params = {"target": args.target, "text": args.text, "window": args.window, "submit": args.submit, "diff": args.diff, "snap": args.snap}
        elif op_name == "keys":
            d_params = {"keys": args.keys, "window": args.window}
        elif op_name in ("focus", "close"):
            d_params = {"window": args.window}
        elif op_name == "launch":
            d_params = {"target": args.target}
        elif op_name == "clipboard-secret":
            op_name = "clipboard_secret"
            d_params = {"text": args.text}
        elif op_name == "foreground":
            op_name = "foreground_check"
            d_params = {"snap_if_dialog": True}

        res = _desktop_exec(op_name, d_params)
        sys.exit(_print_desktop_result(op_name, res, args.as_json))

    if args.cmd == "mcp":
        from snaptab.mcp_server import serve_stdio

        sys.exit(serve_stdio())

    if args.cmd == "doctor":
        daemon = _is_running(DEFAULT_PORT)
        attached = _is_running(DEFAULT_ATTACH_PORT)
        bridge = _ensure_bridge()
        desk = _desktop_status()
        from snaptab.web import NATIVE_CHANNELS

        if args.as_json:
            reach_data = run_reach(["doctor"]) if is_reach_installed() else {"ok": False, "installed": False}
            print(
                _dump_json(
                    {
                        "ok": True,
                        "extension_bridge": bridge or {"connected": False},
                        "extension_dir": str(EXTENSION_DIR),
                        "desktop_uia": {"daemon_running": bool(desk), "port": DEFAULT_DESKTOP_PORT, "supported": os.name == "nt"},
                        "native_web_channels": sorted(NATIVE_CHANNELS),
                        "daemon": daemon or {"running": False, "port": DEFAULT_PORT},
                        "attached_cdp": attached or {"running": False, "port": DEFAULT_ATTACH_PORT},
                        "agent_reach": reach_data,
                    }
                )
            )
            sys.exit(0)
        if bridge and bridge.get("connected"):
            print(f"[snaptab extension bridge] CONNECTED browsers={bridge.get('browsers')} (zero-prompt mode)")
        else:
            print(f"[snaptab extension bridge] LISTENING ws://127.0.0.1:{DEFAULT_BRIDGE_WS_PORT} (load unpacked: {EXTENSION_DIR})")
        if desk:
            print(f"[snaptab desktop uia] DAEMON RUNNING port={DEFAULT_DESKTOP_PORT} (zero-screenshot Windows UIA)")
        elif os.name == "nt":
            print(f"[snaptab desktop uia] READY direct mode (optional user-session daemon: `snaptab app daemon` on port {DEFAULT_DESKTOP_PORT})")
        else:
            print("[snaptab desktop uia] Windows-only (browser & web features active)")
        print(f"[snaptab native web] BUILT-IN channels={', '.join(sorted(NATIVE_CHANNELS))} (0-RAM HTTP/API)")
        if daemon:
            print(f"[snaptab standalone] RUNNING port={DEFAULT_PORT} profile={daemon.get('profile')} channel={daemon.get('channel')} tabs={daemon.get('tabs')}")
        else:
            print(f"[snaptab standalone] STOPPED port={DEFAULT_PORT} (auto-starts on first browser command)")
        if attached:
            print(f"[snaptab cdp] CONNECTED port={DEFAULT_ATTACH_PORT} cdp={attached.get('cdp_url')} tabs={attached.get('tabs')}")
        print("")
        if is_reach_installed():
            print("[agent-reach] INSTALLED (optional extra channels available via `snaptab reach`)")
        else:
            print("[agent-reach] NOT INSTALLED (not required — built-in web engine handles core channels)")
        sys.exit(0)

    if args.cmd == "search":
        from snaptab.web import NATIVE_CHANNELS, format_native_search, search_native

        parts = args.query_parts
        all_channels = NATIVE_CHANNELS | REACH_CHANNELS
        if len(parts) >= 2 and parts[0].lower() in all_channels:
            channel = parts[0].lower()
            query = " ".join(parts[1:])
        else:
            channel = "web"
            query = " ".join(parts)

        if channel in NATIVE_CHANNELS:
            res = search_native(channel, query, limit=args.limit)
            if res.get("ok") or channel != "web":
                if args.as_json:
                    print(_dump_json(res))
                else:
                    out = format_native_search(res, max_chars=args.max_chars)
                    print(out, file=sys.stdout if res.get("ok") else sys.stderr)
                sys.exit(0 if res.get("ok") else 1)

        if is_reach_installed():
            res = run_reach([channel, "search", query, "--limit", str(args.limit)])
            if args.as_json:
                print(_dump_json(res))
            else:
                out = format_reach_compact(res, max_chars=args.max_chars)
                print(out, file=sys.stdout if res.get("ok") else sys.stderr)
            sys.exit(0 if res.get("ok") else 1)

        res = search_native("web", f"{channel} {query}" if channel != "web" else query, limit=args.limit)
        if args.as_json:
            print(_dump_json(res))
        else:
            out = format_native_search(res, max_chars=args.max_chars)
            print(out, file=sys.stdout if res.get("ok") else sys.stderr)
        sys.exit(0 if res.get("ok") else 1)

    if args.cmd == "reach":
        r_args = list(args.reach_args)
        if r_args and r_args[0] == "--":
            r_args = r_args[1:]
        res = run_reach(r_args)
        if args.as_json:
            print(_dump_json(res))
        else:
            print(format_reach_compact(res, max_chars=args.max_chars))
        sys.exit(0 if res.get("ok") else 1)

    # In --attach mode (or Smart Tab-First `go` when extension is already connected), prefer the zero-prompt Extension Bridge!
    use_extension_bridge = False
    if (is_attach and not args.cdp) or args.cmd == "go":
        bst = _bridge_status() if args.cmd == "go" and not is_attach else _ensure_bridge()
        if bst:
            browsers = bst.get("browsers") or []
            want_b = (args.attach_browser or "").lower()
            if want_b == "msedge":
                want_b = "edge"
            if (want_b and want_b in browsers) or (not want_b and len(browsers) > 0):
                use_extension_bridge = True
            elif is_attach:
                # Give extension up to 6s to reconnect if bridge just started
                for _ in range(24):
                    time.sleep(0.25)
                    bst = _bridge_status() or {}
                    browsers = bst.get("browsers") or []
                    if (want_b and want_b in browsers) or (not want_b and len(browsers) > 0):
                        use_extension_bridge = True
                        break

    if args.cmd == "read":
        from snaptab.web import format_native_read, grep_lines, is_antibot_text, read_url_native, truncate_text

        if not args.browser and not is_attach:
            norm_url = (args.url if "://" in args.url else f"https://{args.url}").rstrip("/")
            if not args.full and not args.grep and not args.subtitles:
                from snaptab.cache import get_fresh_cached

                fresh = get_fresh_cached(f"read:{norm_url}", ttl_seconds=60.0)
                if fresh:
                    if args.as_json:
                        print(_dump_json({"ok": True, **fresh}))
                    else:
                        hdr = f"[{fresh.get('source', 'cache')}] {fresh.get('title', '')} | {fresh.get('url', norm_url)}"
                        print(f"{hdr}\n---\n{fresh['text']}")
                    sys.exit(0)
            native_res = read_url_native(args.url, subtitles=bool(args.subtitles))
            if native_res.get("ok"):
                if args.as_json:
                    print(_dump_json(native_res))
                else:
                    if args.grep:
                        print(format_native_read(native_res, max_chars=args.max_chars, grep=args.grep, context=args.context))
                    else:
                        from snaptab.cache import check_or_store
                        from snaptab.security import spotlight_untrusted

                        hdr = f"[{native_res.get('source', 'web')}] {native_res.get('title', '')} | {native_res.get('url', '')}"
                        cached = check_or_store(
                            f"read:{norm_url}",
                            str(native_res.get("text") or "").strip(),
                            max_chars=args.max_chars,
                            allow_dedup=not bool(args.full),
                            meta={
                                "title": native_res.get("title", ""),
                                "url": native_res.get("url", args.url),
                                "source": native_res.get("source", "web"),
                            },
                        )
                        body_out = cached["text"]
                        if not cached.get("unchanged"):
                            body_out = spotlight_untrusted(body_out, url=str(native_res.get("url") or args.url))
                        print(f"{hdr}\n---\n{body_out}")
                sys.exit(0)
            if native_res.get("blocked") or args.subtitles:
                # Respect anti-bot gates and fail loudly when explicit --subtitles cannot be fulfilled.
                if args.as_json:
                    print(_dump_json(native_res))
                else:
                    print(format_native_read(native_res, max_chars=args.max_chars), file=sys.stderr)
                sys.exit(1)
            # If a live browser tab is connected, try reusing/opening via SnapTab Bridge
            bst = _bridge_status()
            if bst and bst.get("connected"):
                use_extension_bridge = True
            elif is_reach_installed():
                reach_res = run_reach(["read", args.url])
                if reach_res.get("ok"):
                    if args.as_json:
                        print(_dump_json(reach_res))
                    else:
                        txt = format_reach_compact(reach_res, max_chars=args.max_chars * 2)
                        if args.grep:
                            txt = grep_lines(txt, args.grep, context=args.context)
                        print(truncate_text(txt, args.max_chars))
                    sys.exit(0)

        if use_extension_bridge:
            open_res = _post(DEFAULT_BRIDGE_HTTP_PORT, "go", {"target": args.url}, browser=args.attach_browser)
            if not open_res.get("ok"):
                sys.exit(_print_result("go", open_res, args.as_json))
            if args.grep:
                g_res = _post(DEFAULT_BRIDGE_HTTP_PORT, "grep", {"pattern": args.grep, "context": args.context}, browser=args.attach_browser)
                sys.exit(_print_result("grep", g_res, args.as_json))
            text_res = _post(DEFAULT_BRIDGE_HTTP_PORT, "text", {"max_chars": args.max_chars}, browser=args.attach_browser)
            if text_res.get("ok") and is_antibot_text(f"{text_res.get('title', '')}\n{text_res.get('text', '')}"):
                blocked_res = {
                    "ok": False,
                    "blocked": True,
                    "error": "Site returned a human-verification / anti-bot challenge in browser tab. Complete it manually first.",
                }
                sys.exit(_print_result("text", blocked_res, args.as_json))
            sys.exit(_print_result("text", text_res, args.as_json))

        _ensure_daemon(port, args.profile, args.headed, args.channel, cdp_url=_resolve_cdp())
        open_res = _post(port, "open", {"url": args.url, "wait_until": "domcontentloaded"})
        if not open_res.get("ok"):
            sys.exit(_print_result("open", open_res, args.as_json))
        if args.grep:
            g_res = _post(port, "grep", {"pattern": args.grep, "context": args.context})
            sys.exit(_print_result("grep", g_res, args.as_json))
        text_res = _post(port, "text", {"max_chars": args.max_chars})
        if text_res.get("ok") and is_antibot_text(f"{text_res.get('title', '')}\n{text_res.get('text', '')}"):
            blocked_res = {
                "ok": False,
                "blocked": True,
                "error": "Site returned a human-verification / anti-bot challenge in standalone browser. Complete verification in a visible browser tab instead.",
            }
            sys.exit(_print_result("text", blocked_res, args.as_json))
        sys.exit(_print_result("text", text_res, args.as_json))

    # Handle mixed browser + desktop (`app.*`) steps in `run` and `macro run`
    mixed_steps: list[dict[str, Any]] | None = None
    if args.cmd == "run":
        mixed_steps = _parse_steps_input(args.steps, args.file)
    elif args.cmd == "macro" and args.macro_cmd == "run":
        from snaptab.macros import load_macro, render_macro_steps

        try:
            mdata = load_macro(args.name)
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)
        vars_dict: dict[str, str] = {}
        for pair in args.var:
            if "=" not in pair:
                print(f"ERROR: --var must be KEY=VALUE, got '{pair}'", file=sys.stderr)
                sys.exit(1)
            k, v = pair.split("=", 1)
            vars_dict[k] = v
        try:
            mixed_steps = render_macro_steps(mdata["steps"], vars_dict)
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            sys.exit(1)

    if mixed_steps is not None and any(str(s.get("op", "")).startswith("app.") for s in mixed_steps):
        has_browser_steps = any(not str(s.get("op", "")).startswith("app.") for s in mixed_steps)
        if has_browser_steps and not use_extension_bridge:
            if is_attach and not args.cdp:
                print("ERROR: SnapTab Bridge extension is not connected.", file=sys.stderr)
                sys.exit(1)
            _ensure_daemon(port, args.profile, args.headed, args.channel, cdp_url=_resolve_cdp())
        last_res: dict[str, Any] = {"ok": True}
        completed = 0
        for idx, step in enumerate(mixed_steps):
            sop = str(step.get("op") or "")
            sparams = {k: v for k, v in step.items() if k != "op"}
            if sop.startswith("app."):
                last_res = _desktop_exec(sop[4:], sparams)
            elif use_extension_bridge:
                last_res = _post(DEFAULT_BRIDGE_HTTP_PORT, sop, sparams, browser=args.attach_browser)
            else:
                last_res = _post(port, sop, sparams)
            completed += 1
            if not last_res.get("ok", True):
                err_res = {"ok": False, "failed_step": idx, "step": step, **last_res}
                sys.exit(_print_result("run", err_res, args.as_json))
        sys.exit(_print_result("run", {"ok": True, "steps_completed": completed, "last": last_res}, args.as_json))

    # Trace-JIT Macro Runner: automatically engage when a macro uses `intent` (4-shape PIC) or `assert` post-condition guards
    if (
        args.cmd == "macro"
        and args.macro_cmd == "run"
        and mixed_steps is not None
        and any(isinstance(s, dict) and (s.get("intent") or s.get("assert")) for s in mixed_steps)
    ):
        from snaptab.macros import run_macro_trace_jit

        if not use_extension_bridge:
            if is_attach and not args.cdp:
                print("ERROR: SnapTab Bridge extension is not connected.", file=sys.stderr)
                sys.exit(1)
            _ensure_daemon(port, args.profile, args.headed, args.channel, cdp_url=_resolve_cdp())

        def _jit_dispatch(sop: str, sparams: dict[str, Any]) -> dict[str, Any]:
            if use_extension_bridge:
                return _post(DEFAULT_BRIDGE_HTTP_PORT, sop, sparams, browser=args.attach_browser)
            return _post(port, sop, sparams)

        jit_res = run_macro_trace_jit(
            mixed_steps,
            _jit_dispatch,
            current_url_fn=lambda: str(_jit_dispatch("ping", {}).get("url") or ""),
        )
        sys.exit(_print_result("run", jit_res, args.as_json))

    # Daemon-only Tier-1 Shadow API and Tier-3 Vision Crop CLI commands
    if args.cmd in ("shadow-apis", "shadow-replay", "vision-crop"):
        _ensure_daemon(port, args.profile, args.headed, args.channel, cdp_url=_resolve_cdp())
        if args.cmd == "shadow-apis":
            res = _post(port, "shadow_apis", {"domain": args.domain})
        elif args.cmd == "shadow-replay":
            res = _post(port, "shadow_replay", {"key": args.key, "body": args.body})
        else:
            res = _post(port, "vision_crop", {"selector": args.selector, "path": args.path, "max_edge": args.max_edge})
        sys.exit(_print_result(args.cmd.replace("-", "_"), res, args.as_json))

    if not use_extension_bridge:
        if is_attach and not args.cdp:
            print(
                "ERROR: SnapTab Bridge extension is not connected yet.\n"
                "One-time setup (zero prompts, works in Chrome / Edge / Brave):\n"
                "  1. Open chrome://extensions (or edge://extensions)\n"
                "  2. Turn on 'Developer mode' (top-right)\n"
                f"  3. Click 'Load unpacked' and select: {EXTENSION_DIR}\n"
                "(Or pass --cdp http://127.0.0.1:9222 to use raw CDP instead.)",
                file=sys.stderr,
            )
            sys.exit(1)
        _ensure_daemon(port, args.profile, args.headed, args.channel, cdp_url=_resolve_cdp())

    params: dict[str, Any] = {}
    if args.cmd == "open":
        params = {"url": args.url, "snap": args.snap, "limit": args.limit, "wait_until": args.wait_until}
    elif args.cmd == "go":
        params = {
            "target": args.target,
            "snap": args.snap,
            "limit": args.limit,
            "keep": bool(args.keep),
            "new_tab": bool(args.new_tab),
        }
    elif args.cmd == "fetch":
        hdrs: dict[str, str] = {}
        for h in args.header:
            if ":" in h:
                k, v = h.split(":", 1)
                hdrs[k.strip()] = v.strip()
        params = {"url": args.url, "method": args.method, "headers": hdrs, "body": args.body, "max_chars": args.max_chars}
    elif args.cmd == "snap":
        params = {
            "detail": args.detail,
            "limit": args.limit,
            "selector": args.selector,
            "viewport_only": args.viewport_only,
            "all": args.all,
            "diff": args.diff,
            "since": args.since,
            "hrefs": args.hrefs,
            "match": args.match,
            "only": args.only,
        }
    elif args.cmd == "text":
        params = {"max_chars": args.max_chars, "selector": args.selector}
    elif args.cmd == "grep":
        params = {
            "pattern": args.pattern,
            "context": args.context,
            "max_matches": args.max_matches,
            "selector": args.selector,
        }
    elif args.cmd == "forms":
        params = {"all": args.all}
    elif args.cmd == "tables":
        params = {"max_tables": args.max_tables, "max_rows": args.max_rows}
    elif args.cmd == "click":
        params = {"target": args.target, "wait_ms": args.wait_ms, "settle": args.settle, "diff": args.diff, "snap": args.snap}
    elif args.cmd == "hover":
        params = {"target": args.target}
    elif args.cmd == "fill":
        params = {"target": args.target, "text": args.text, "submit": args.submit, "settle": args.settle, "diff": args.diff, "snap": args.snap}
    elif args.cmd == "type":
        params = {
            "target": args.target,
            "text": args.text,
            "delay_ms": args.delay_ms,
            "clear": args.clear,
            "submit": args.submit,
            "settle": args.settle,
            "diff": args.diff,
            "snap": args.snap,
        }
    elif args.cmd in ("back", "forward", "reload"):
        params = {}
    elif args.cmd == "press":
        params = {"key": args.key, "target": args.target, "settle": args.settle, "diff": args.diff, "snap": args.snap}
    elif args.cmd == "select":
        params = {"target": args.target, "value": args.value, "settle": args.settle, "diff": args.diff, "snap": args.snap}
    elif args.cmd == "scroll":
        params = {"direction": args.direction, "px": args.px}
    elif args.cmd == "wait":
        params = {"ms": args.ms, "selector": args.selector}
    elif args.cmd == "assert":
        params = {
            "url_contains": args.url_contains,
            "text_contains": args.text_contains,
            "exists": args.exists,
            "timeout_ms": args.timeout_ms,
            "poll_ms": args.poll_ms,
        }
    elif args.cmd == "eval":
        params = {"js": args.js}
    elif args.cmd == "upload":
        import base64
        import mimetypes

        fpath = Path(args.path).expanduser().resolve()
        if not fpath.is_file():
            print(f"ERROR: File not found: {fpath}", file=sys.stderr)
            sys.exit(1)
        if use_extension_bridge:
            raw_bytes = fpath.read_bytes()
            if len(raw_bytes) > 25 * 1024 * 1024:
                print("ERROR: File exceeds 25 MB extension bridge upload limit.", file=sys.stderr)
                sys.exit(1)
            mime, _ = mimetypes.guess_type(fpath.name)
            params = {
                "target": args.target or "",
                "filename": fpath.name,
                "mime": mime or "application/octet-stream",
                "base64": base64.b64encode(raw_bytes).decode("ascii"),
            }
        else:
            params = {"target": args.target or "", "path": str(fpath)}
    elif args.cmd in ("run", "macro"):
        params = {"steps": mixed_steps or []}
    elif args.cmd == "tab":
        params = {"index": args.index, "snap": args.snap, "diff": args.diff, "keep": bool(args.keep)}
    elif args.cmd == "newtab":
        params = {"url": args.url}
    elif args.cmd == "closetab":
        params = {"index": args.index}
    elif args.cmd == "screenshot":
        params = {"path": args.path, "full_page": args.full_page}
    elif args.cmd == "form-fill":
        params = {
            "values": args.values,
            "submit": bool(args.submit),
            "allow_sensitive": bool(args.allow_sensitive),
            "settle": bool(args.settle),
            "diff": bool(args.diff),
            "snap": bool(args.snap),
        }
    elif args.cmd == "find":
        params = {"query": args.query, "min_score": args.min_score, "min_margin": args.min_margin}
    elif args.cmd == "eval-proc":
        parsed_args = json.loads(args.proc_args) if args.proc_args else None
        params = {"name": args.name, "js": args.js, "args": parsed_args}

    if args.cmd == "dismiss-cookies":
        from snaptab.action_cache import bump_hit, lookup_action, record_action

        def _send_b(op_name: str, op_params: dict[str, Any]) -> dict[str, Any]:
            if use_extension_bridge:
                return _post(DEFAULT_BRIDGE_HTTP_PORT, op_name, op_params, browser=args.attach_browser)
            return _post(port, op_name, op_params)

        cur_url = str(_send_b("ping", {}).get("url") or "")
        cached_entry = lookup_action(cur_url, "__cookie_dismiss__")
        cached_sels = (cached_entry or {}).get("selectors") or []
        res_dc = _send_b("dismiss_cookies", {"cached_selectors": cached_sels})
        # Strictly only learn from verified dismissals (never cache failed attempts)
        if res_dc.get("ok") and res_dc.get("dismissed") and res_dc.get("selector"):
            if res_dc.get("from_cache"):
                bump_hit(cur_url, "__cookie_dismiss__")
            else:
                record_action(
                    str(res_dc.get("url") or cur_url),
                    "__cookie_dismiss__",
                    "click",
                    [str(res_dc["selector"])],
                    meta={"tag": "button", "label": str(res_dc.get("label") or "")},
                )
        sys.exit(_print_result("dismiss_cookies", res_dc, args.as_json))

    if args.cmd == "replay":
        from snaptab.action_cache import (
            bump_hit,
            extract_durable_selectors,
            find_self_heal_candidate,
            lookup_action,
        )

        def _send_browser(op_name: str, op_params: dict[str, Any]) -> dict[str, Any]:
            if use_extension_bridge:
                return _post(DEFAULT_BRIDGE_HTTP_PORT, op_name, op_params, browser=args.attach_browser)
            return _post(port, op_name, op_params)

        ping_res = _send_browser("ping", {})
        cur_url = str(ping_res.get("url") or "")
        entry = lookup_action(cur_url, args.intent)
        if not entry:
            miss = {"ok": False, "cache_miss": True, "error": f"No cached action for intent '{args.intent}' on '{cur_url}'. Record once with --cache-as {args.intent}."}
            sys.exit(_print_result("replay", miss, args.as_json))

        op_cached = str(entry["op"])
        base_params = dict(entry.get("params") or {})
        if args.text is not None:
            base_params["text"] = args.text
        if args.value is not None:
            base_params["value"] = args.value
        if args.submit:
            base_params["submit"] = True
        if args.settle:
            base_params["settle"] = True
        if args.diff:
            base_params["diff"] = True
        if args.snap:
            base_params["snap"] = True

        # 1. Fast 0-token path: one call resolves all cached selectors in-page (no per-selector timeouts)
        cached_selectors = [str(x) for x in (entry.get("selectors") or []) if str(x).strip()]
        if cached_selectors:
            try_params = {**base_params, "selector_candidates": cached_selectors, "timeout": 2500}
            res_try = _send_browser(op_cached, try_params)
            if res_try.get("ok"):
                bump_hit(cur_url, args.intent)
                res_try["cache_hit"] = True
                res_try["selector_used"] = str(res_try.get("selector_used") or cached_selectors[0])
                sys.exit(_print_result("replay", res_try, args.as_json))

        # 2. Automatic self-healing fallback
        heal_target: str | None = args.fallback
        if not heal_target:
            snap_res = _send_browser("snap", {"all": True, "limit": 120})
            if snap_res.get("ok"):
                cand = find_self_heal_candidate(entry, snap_res.get("items") or [])
                if cand is not None:
                    heal_target = str(cand["ref"])

        if heal_target:
            insp = _send_browser("inspect_target", {"target": heal_target})
            new_meta = insp.get("meta") if insp.get("ok") else None
            new_sels = extract_durable_selectors(new_meta, fallback_target=heal_target)
            res_heal = _send_browser(op_cached, {**base_params, "target": heal_target, "timeout": 5000})
            if res_heal.get("ok"):
                bump_hit(cur_url, args.intent, healed=True, new_selectors=new_sels or None, new_meta=new_meta)
                res_heal["cache_hit"] = True
                res_heal["healed"] = True
                if new_sels:
                    res_heal["healed_selector"] = new_sels[0]
                sys.exit(_print_result("replay", res_heal, args.as_json))

        fail_res = {
            "ok": False,
            "cache_miss": True,
            "error": f"Cached action '{args.intent}' failed all selectors and could not auto-heal on '{cur_url}'.",
        }
        sys.exit(_print_result("replay", fail_res, args.as_json))

    op_to_send = {"macro": "run", "form-fill": "form_fill", "eval-proc": "eval_proc"}.get(args.cmd, args.cmd)
    cache_as = getattr(args, "cache_as", None)
    pre_inspect: dict[str, Any] | None = None
    if cache_as and op_to_send in ("click", "fill", "type", "select", "press") and params.get("target") is not None:
        if use_extension_bridge:
            pre_inspect = _post(DEFAULT_BRIDGE_HTTP_PORT, "inspect_target", {"target": params["target"]}, browser=args.attach_browser)
        else:
            pre_inspect = _post(port, "inspect_target", {"target": params["target"]})

    if use_extension_bridge and os.name == "nt" and op_to_send in ("click", "fill", "type", "press"):
        params["preferTrusted"] = True
    if use_extension_bridge:
        res = _post(DEFAULT_BRIDGE_HTTP_PORT, op_to_send, params, browser=args.attach_browser)
        if os.name == "nt" and isinstance(res, dict) and res.get("ok") and res.get("trustedKey"):
            t_key = str(res.pop("trustedKey"))
            win_title = str(res.get("title") or "").strip() or "Chrome"
            _desktop_exec("keys", {"window": win_title, "keys": t_key})
            res["trusted_key"] = t_key
    else:
        res = _post(port, op_to_send, params)

    if cache_as and isinstance(res, dict) and res.get("ok"):
        from snaptab.action_cache import extract_durable_selectors, record_action

        meta = (pre_inspect or {}).get("meta") if (pre_inspect or {}).get("ok") else None
        rec_url = str((pre_inspect or {}).get("url") or res.get("url") or "")
        sels = extract_durable_selectors(meta, fallback_target=str(params.get("target") or ""))
        if rec_url and sels:
            rec_params = {k: v for k, v in params.items() if k in ("text", "value", "key", "submit", "clear")}
            record_action(rec_url, cache_as, op_to_send, sels, meta=meta, params=rec_params)
            res["cached_as"] = cache_as
            res["cached_selectors"] = sels[:2]

    if op_to_send == "text" and isinstance(res, dict) and params.get("selector"):
        res["_selector"] = params["selector"]
    sys.exit(_print_result(op_to_send, res, args.as_json, full_urls=bool(getattr(args, "full", False))))


if __name__ == "__main__":
    main()
