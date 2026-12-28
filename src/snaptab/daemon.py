"""Persistent local HTTP daemon managing a single Playwright browser context."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from snaptab.config import STATE_DIR, validate_local_request
from snaptab.dom import (
    DISMISS_COOKIES_JS,
    FORMS_JS,
    GREP_JS,
    SETTLE_JS,
    SNAP_JS,
    TABLES_JS,
    TEXT_JS,
    SnapRingBuffer,
    collapse_repeated_items,
    fold_repeating_cards_toon,
)


def state_file(port: int) -> Path:
    return STATE_DIR / f"daemon-{port}.json"


class BrowserController:
    """Owns a Playwright persistent context or attaches to a live Chromium browser via CDP."""

    def __init__(
        self,
        profile: str = "default",
        headed: bool = False,
        channel: str | None = None,
        cdp_url: str | None = None,
    ):
        self.profile = profile
        self.headed = headed
        self.channel = channel
        self.cdp_url = cdp_url
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._ctx: BrowserContext | None = None
        self._active_index: int = 0
        self._ring = SnapRingBuffer(maxlen=32)
        self._start_browser()

    def _start_browser(self) -> None:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self._pw = sync_playwright().start()

        if self.cdp_url:
            try:
                self._browser = self._pw.chromium.connect_over_cdp(self.cdp_url, timeout=60000)
            except Exception as exc:
                self._pw.stop()
                self._pw = None
                raise RuntimeError(
                    f"Could not attach to live browser at {self.cdp_url}: {exc}\n"
                    "Enable remote debugging in Chrome (chrome://inspect/#remote-debugging) "
                    "or start Chrome/Edge/Brave with --remote-debugging-port=9222."
                ) from exc
            if self._browser.contexts:
                self._ctx = self._browser.contexts[0]
            else:
                self._ctx = self._browser.new_context()
            self.channel = "cdp"
            self.headed = True
            self._active_index = 0
            return

        profile_dir = STATE_DIR / "profiles" / self.profile
        profile_dir.mkdir(parents=True, exist_ok=True)

        channels_to_try: list[str | None] = (
            [self.channel] if self.channel else ["chrome", "msedge", None]
        )
        errors: list[str] = []
        for ch in channels_to_try:
            try:
                kwargs: dict[str, Any] = {
                    "user_data_dir": str(profile_dir),
                    "headless": not self.headed,
                    "viewport": {"width": 1280, "height": 800},
                    "args": ["--disable-blink-features=AutomationControlled"],
                }
                if ch:
                    kwargs["channel"] = ch
                self._ctx = self._pw.chromium.launch_persistent_context(**kwargs)
                self.channel = ch or "chromium"
                break
            except Exception as exc:
                errors.append(f"{ch or 'chromium'}: {exc}")
        if self._ctx is None:
            raise RuntimeError(f"Failed to launch browser ({'; '.join(errors)})")

        if not self._ctx.pages:
            self._ctx.new_page()
        self._active_index = 0

    def _all_pages(self) -> list[Page]:
        if self._browser is not None:
            pages: list[Page] = []
            for ctx in self._browser.contexts:
                for p in ctx.pages:
                    if not p.is_closed():
                        pages.append(p)
            return pages
        assert self._ctx is not None
        return [p for p in self._ctx.pages if not p.is_closed()]

    @property
    def page(self) -> Page:
        pages = self._all_pages()
        if not pages:
            assert self._ctx is not None
            p = self._ctx.new_page()
            self._active_index = 0
            return p
        if self._active_index >= len(pages):
            self._active_index = len(pages) - 1
        return pages[self._active_index]

    def close(self) -> None:
        try:
            if self._browser is not None:
                # Disconnect from external browser without closing the user's windows/tabs
                self._browser.close()
            elif self._ctx is not None:
                self._ctx.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass

    def _resolve_locator(self, target: str | int):
        p = self.page
        s = str(target).strip()
        if s.startswith("@"):
            s = s[1:]
        if s.isdigit():
            sel = f'[data-st-ref="{s}"]'
            loc = p.locator(sel).first
            try:
                if loc.count() > 0:
                    return loc
            except Exception:
                pass
            for fr in p.frames:
                if fr == p.main_frame:
                    continue
                try:
                    floc = fr.locator(sel).first
                    if floc.count() > 0:
                        return floc
                except Exception:
                    continue
            return loc
        if s.startswith("text="):
            needle = s[5:]
            loc = p.get_by_text(needle, exact=False).first
            try:
                if loc.count() > 0:
                    return loc
            except Exception:
                pass
            for fr in p.frames:
                if fr == p.main_frame:
                    continue
                try:
                    floc = fr.get_by_text(needle, exact=False).first
                    if floc.count() > 0:
                        return floc
                except Exception:
                    continue
            return loc
        loc = p.locator(s).first
        try:
            if loc.count() > 0:
                return loc
        except Exception:
            pass
        for fr in p.frames:
            if fr == p.main_frame:
                continue
            try:
                floc = fr.locator(s).first
                if floc.count() > 0:
                    return floc
            except Exception:
                continue
        return loc

    def _maybe_settle(self, params: dict[str, Any]) -> None:
        if params.get("settle"):
            try:
                self.page.evaluate(
                    SETTLE_JS,
                    {"idleMs": int(params.get("idle_ms", 150)), "maxMs": int(params.get("max_ms", 3000))},
                )
            except Exception:
                pass
        elif params.get("wait_ms"):
            self.page.wait_for_timeout(int(params["wait_ms"]))

    def _attach_post_snap(self, res: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
        self._maybe_settle(params)
        if (params.get("diff") or params.get("snap")) and res.get("ok"):
            snap_res = self.execute(
                "snap",
                {
                    "detail": params.get("detail", "summary"),
                    "limit": int(params.get("limit", 50)),
                    "viewport_only": bool(params.get("viewport_only", False)),
                    "diff": bool(params.get("diff")),
                    "hrefs": bool(params.get("hrefs", False)),
                    "all": bool(params.get("all", False)),
                    "match": params.get("match"),
                    "only": params.get("only"),
                    "_from_action": True,
                },
            )
            if snap_res.get("ok"):
                res["snap"] = snap_res
        return res

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "ping":
            if self._browser is not None and not self._browser.is_connected():
                return {"ok": False, "error": "detached"}
            pages = self._all_pages()
            return {
                "ok": True,
                "profile": self.profile,
                "headed": self.headed,
                "channel": self.channel,
                "cdp_url": self.cdp_url,
                "tabs": len(pages),
                "url": self.page.url if pages else "",
            }

        if op == "open" or op == "goto":
            url = params["url"]
            if not url.startswith(("http://", "https://", "file://", "about:")):
                url = "https://" + url
            wait_until = params.get("wait_until", "domcontentloaded")
            timeout = int(params.get("timeout", 30000))
            self.page.goto(url, wait_until=wait_until, timeout=timeout)
            result: dict[str, Any] = {
                "ok": True,
                "url": self.page.url,
                "title": self.page.title(),
            }
            if params.get("snap"):
                snap_res = self.execute(
                    "snap",
                    {
                        "limit": int(params.get("limit", 50)),
                        "viewport_only": bool(params.get("viewport_only", False)),
                        "all": bool(params.get("all", False)),
                        "hrefs": bool(params.get("hrefs", False)),
                        "match": params.get("match"),
                        "only": params.get("only"),
                    },
                )
                result["snap"] = snap_res
            return result

        if op == "snap":
            data = self.page.evaluate(
                SNAP_JS,
                {
                    "detail": params.get("detail", "summary"),
                    "limit": int(params.get("limit", 50)),
                    "selector": params.get("selector"),
                    "viewportOnly": bool(params.get("viewport_only", False)),
                    "all": bool(params.get("all", False)),
                    "hrefs": bool(params.get("hrefs", False)),
                    "match": params.get("match"),
                    "only": params.get("only"),
                },
            )
            res = {"ok": "error" not in data, **data}
            tab_key = f"tab:{self._active_index}"
            if res.get("ok"):
                if not params.get("all") and isinstance(res.get("items"), list):
                    rem, toon_blocks = fold_repeating_cards_toon(res["items"])
                    if toon_blocks:
                        res["toon_blocks"] = toon_blocks
                    res["items"] = collapse_repeated_items(rem)
                    res["shown"] = len(res["items"])
                self._ring.record(tab_key, res, is_action=bool(params.get("_from_action")))
            since_seq = params.get("since")
            if (params.get("diff") or since_seq is not None) and res.get("ok"):
                return self._ring.diff_from(
                    tab_key,
                    res,
                    since_seq=int(since_seq) if since_seq is not None else None,
                )
            return res

        if op == "text":
            data = self.page.evaluate(
                TEXT_JS,
                {
                    "maxChars": int(params.get("max_chars", 3500)),
                    "selector": params.get("selector"),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "grep":
            data = self.page.evaluate(
                GREP_JS,
                {
                    "pattern": params.get("pattern", ""),
                    "context": int(params.get("context", 0)),
                    "maxMatches": int(params.get("max_matches", 20)),
                    "selector": params.get("selector"),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "forms":
            data = self.page.evaluate(FORMS_JS, {"all": bool(params.get("all", False))})
            return {"ok": "error" not in data, **data}

        if op == "tables":
            data = self.page.evaluate(
                TABLES_JS,
                {
                    "maxTables": int(params.get("max_tables", 5)),
                    "maxRows": int(params.get("max_rows", 30)),
                },
            )
            return {"ok": "error" not in data, **data}

        if op == "click":
            target = params.get("ref") if params.get("ref") is not None else params["target"]
            loc = self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            loc.click(timeout=timeout)
            return self._attach_post_snap(
                {"ok": True, "url": self.page.url, "title": self.page.title()}, params
            )

        if op == "hover":
            target = params.get("ref") if params.get("ref") is not None else params["target"]
            loc = self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            loc.hover(timeout=timeout)
            return {"ok": True}

        if op == "fill":
            target = params.get("ref") if params.get("ref") is not None else params["target"]
            text = str(params["text"])
            loc = self._resolve_locator(target)
            timeout = int(params.get("timeout", 10000))
            loc.scroll_into_view_if_needed(timeout=timeout)
            try:
                loc.fill(text, timeout=timeout)
            except Exception:
                # Fallback for contenteditable / custom React/editor widgets
                loc.click(timeout=timeout)
                self.page.keyboard.press("Control+A")
                self.page.keyboard.press("Backspace")
                self.page.keyboard.type(text, delay=10)
            if params.get("submit"):
                loc.press("Enter")
            return self._attach_post_snap({"ok": True, "url": self.page.url}, params)

        if op == "type":
            target = params.get("ref") if params.get("ref") is not None else params.get("target")
            text = str(params["text"])
            delay = int(params.get("delay_ms", 20))
            if target is not None:
                loc = self._resolve_locator(target)
                timeout = int(params.get("timeout", 10000))
                loc.scroll_into_view_if_needed(timeout=timeout)
                loc.click(timeout=timeout)
            if params.get("clear"):
                self.page.keyboard.press("Control+A")
                self.page.keyboard.press("Backspace")
            self.page.keyboard.type(text, delay=delay)
            if params.get("submit"):
                self.page.keyboard.press("Enter")
            return self._attach_post_snap({"ok": True, "url": self.page.url}, params)

        if op == "back":
            self.page.go_back(wait_until="domcontentloaded", timeout=15000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "forward":
            self.page.go_forward(wait_until="domcontentloaded", timeout=15000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "reload":
            self.page.reload(wait_until="domcontentloaded", timeout=20000)
            return {"ok": True, "url": self.page.url, "title": self.page.title()}

        if op == "press":
            key = params["key"]
            target = params.get("ref") or params.get("target")
            if target is not None:
                self._resolve_locator(target).press(key)
            else:
                self.page.keyboard.press(key)
            return self._attach_post_snap(
                {"ok": True, "url": self.page.url, "title": self.page.title()}, params
            )

        if op == "select":
            target = params.get("ref") if params.get("ref") is not None else params["target"]
            value = str(params["value"])
            loc = self._resolve_locator(target)
            loc.select_option(value=value)
            return self._attach_post_snap({"ok": True}, params)

        if op == "scroll":
            direction = params.get("direction", "down")
            px = int(params.get("px", 800))
            if direction == "down":
                self.page.evaluate(f"window.scrollBy(0, {px})")
            elif direction == "up":
                self.page.evaluate(f"window.scrollBy(0, {-px})")
            elif direction == "top":
                self.page.evaluate("window.scrollTo(0, 0)")
            elif direction == "bottom":
                self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            pos = self.page.evaluate("({y: Math.round(window.scrollY), h: document.body.scrollHeight})")
            return {"ok": True, **pos}

        if op == "wait":
            if params.get("selector"):
                self.page.wait_for_selector(params["selector"], timeout=int(params.get("timeout", 15000)))
            else:
                self.page.wait_for_timeout(int(params.get("ms", 1000)))
            return {"ok": True, "url": self.page.url}

        if op == "assert":
            url_contains = params.get("url_contains")
            text_contains = params.get("text_contains")
            exists = params.get("exists")
            timeout_ms = max(100, int(params.get("timeout_ms", 5000)))
            poll_ms = max(50, int(params.get("poll_ms", 200)))
            if not any([url_contains, text_contains, exists]):
                return {"ok": False, "error": "assert requires at least one of url_contains, text_contains, or exists"}
            deadline = time.monotonic() + (timeout_ms / 1000.0)
            last_reason = "assertion failed"
            while True:
                ok_all = True
                if url_contains and str(url_contains).lower() not in (self.page.url or "").lower():
                    ok_all = False
                    last_reason = f"URL '{self.page.url}' does not contain '{url_contains}'"
                if ok_all and exists:
                    try:
                        if self._resolve_locator(exists).count() < 1:
                            ok_all = False
                            last_reason = f"Target does not exist: {exists}"
                    except Exception as exc:
                        ok_all = False
                        last_reason = f"Target check failed ({exists}): {exc}"
                if ok_all and text_contains:
                    try:
                        body_txt = self.page.evaluate("() => (document.body && (document.body.innerText || document.body.textContent)) || ''")
                        if str(text_contains).lower() not in str(body_txt).lower():
                            ok_all = False
                            last_reason = f"Page text does not contain '{text_contains}'"
                    except Exception as exc:
                        ok_all = False
                        last_reason = f"Text check failed: {exc}"
                if ok_all:
                    return {"ok": True, "asserted": True, "url": self.page.url}
                if time.monotonic() >= deadline:
                    return {"ok": False, "error": f"Assertion failed after {timeout_ms}ms: {last_reason}", "url": self.page.url}
                self.page.wait_for_timeout(poll_ms)

        if op == "eval":
            expr = params["js"]
            res = self.page.evaluate(expr)
            return {"ok": True, "result": res}

        if op == "dismiss_cookies":
            cached_sels = params.get("cached_selectors") or []
            res = self.page.evaluate(DISMISS_COOKIES_JS, {"cachedSelectors": cached_sels})
            return res if isinstance(res, dict) else {"ok": False, "error": "dismiss_cookies failed"}

        if op == "inspect_target":
            target = params.get("ref") if params.get("ref") is not None else params.get("target")
            if target is None:
                return {"ok": False, "error": "Missing target to inspect"}
            try:
                loc = self._resolve_locator(target)
                meta = loc.evaluate(
                    """(el) => ({
                      tag: (el.tagName || '').toLowerCase(),
                      id: el.id || '',
                      testid: el.getAttribute('data-testid') || el.getAttribute('data-test') || '',
                      name: el.getAttribute('name') || '',
                      aria_label: el.getAttribute('aria-label') || el.getAttribute('title') || '',
                      placeholder: el.getAttribute('placeholder') || '',
                      role: el.getAttribute('role') || '',
                      label: String(el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
                      is_password: (el.getAttribute('type') || '').toLowerCase() === 'password',
                    })""",
                    timeout=3000,
                )
                return {"ok": True, "url": self.page.url, "meta": meta}
            except Exception as exc:
                return {"ok": False, "error": str(exc), "url": self.page.url}

        if op == "upload":
            file_path = str(Path(params["path"]).expanduser().resolve())
            target = str(params.get("target") or "").strip()
            loc = self._resolve_locator(target) if target else self.page.locator('input[type="file"]').first
            loc.set_input_files(file_path, timeout=15000)
            return {"ok": True, "filename": Path(file_path).name, "path": file_path}

        if op == "fetch":
            fetch_js = """async (opts) => {
              try {
                const init = { method: (opts.method || 'GET').toUpperCase(), credentials: 'include', headers: opts.headers || {} };
                if (opts.body != null && init.method !== 'GET' && init.method !== 'HEAD') {
                  init.body = typeof opts.body === 'string' ? opts.body : JSON.stringify(opts.body);
                }
                const resp = await fetch(opts.url, init);
                const text = await resp.text();
                const maxC = Number(opts.max_chars || 3500);
                const truncated = text.length > maxC;
                const body = truncated ? text.slice(0, maxC) + `\\n... [truncated ${maxC}/${text.length} chars]` : text;
                return { ok: resp.ok, status: resp.status, content_type: resp.headers.get('content-type') || '', url: resp.url || opts.url, truncated, body };
              } catch (err) {
                return { ok: false, error: String(err && err.message ? err.message : err) };
              }
            }"""
            return self.page.evaluate(fetch_js, params)

        if op == "go":
            raw_target = str(params.get("target") or params.get("url") or "").strip()
            if not raw_target:
                return {"ok": False, "error": "Missing target URL or keyword"}
            pages = self._all_pages()
            needle = raw_target.lower()
            for i, p in enumerate(pages):
                if needle in (p.url or "").lower() or needle in (p.title() or "").lower():
                    self._active_index = i
                    p.bring_to_front()
                    return self._attach_post_snap(
                        {"ok": True, "reused": True, "index": i, "title": p.title(), "url": p.url},
                        params,
                    )
            looks_like_url = bool(
                re.match(r"^(https?://|file://)", raw_target, re.I)
                or (re.match(r"^[\w-]+(\.[\w-]+)+([/:?#].*)?$", raw_target) and " " not in raw_target)
            )
            if not looks_like_url:
                return {"ok": False, "error": f"No open tab matching '{raw_target}' and it is not a URL."}
            return self.execute("open", {**params, "url": raw_target})

        if op == "tabs":
            pages = self._all_pages()
            return {
                "ok": True,
                "active": min(self._active_index, max(0, len(pages) - 1)),
                "tabs": [{"index": i, "title": p.title(), "url": p.url} for i, p in enumerate(pages)],
            }

        if op == "tab":
            pages = self._all_pages()
            target = str(params["index"]).strip()
            idx: int | None = None
            if target.isdigit():
                idx = int(target)
                if idx < 0 or idx >= len(pages):
                    return {"ok": False, "error": f"Tab index out of range: {idx} (0..{len(pages)-1})"}
            else:
                needle = target.lower()
                for i, p in enumerate(pages):
                    if needle in (p.title() or "").lower() or needle in (p.url or "").lower():
                        idx = i
                        break
                if idx is None:
                    return {"ok": False, "error": f"No open tab matching '{target}'"}
            self._active_index = idx
            pages[idx].bring_to_front()
            return self._attach_post_snap(
                {"ok": True, "index": idx, "title": pages[idx].title(), "url": pages[idx].url},
                params,
            )

        if op == "newtab":
            assert self._ctx is not None
            p = self._ctx.new_page()
            pages = self._all_pages()
            self._active_index = len(pages) - 1
            if params.get("url"):
                url = params["url"]
                if not url.startswith(("http://", "https://", "file://", "about:")):
                    url = "https://" + url
                p.goto(url, wait_until="domcontentloaded", timeout=30000)
            return {"ok": True, "index": self._active_index, "title": p.title(), "url": p.url}

        if op == "closetab":
            pages = self._all_pages()
            idx = int(params["index"]) if params.get("index") is not None else self._active_index
            if 0 <= idx < len(pages):
                pages[idx].close()
                self._active_index = max(0, min(self._active_index, len(pages) - 2))
            return {"ok": True, "remaining": len(self._all_pages())}

        if op == "screenshot":
            path = Path(params["path"]).expanduser().resolve()
            path.parent.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(path), full_page=bool(params.get("full_page", False)))
            return {"ok": True, "path": str(path)}

        if op == "run":
            steps = params.get("steps", [])
            if not isinstance(steps, list):
                return {"ok": False, "error": "steps must be a JSON list"}
            last_res: dict[str, Any] = {"ok": True}
            completed = 0
            for idx, step in enumerate(steps):
                step_op = step.get("op")
                if not step_op or step_op == "run":
                    return {"ok": False, "error": f"Invalid op at step {idx}: {step_op}"}
                step_params = {k: v for k, v in step.items() if k != "op"}
                last_res = self.execute(step_op, step_params)
                completed += 1
                if not last_res.get("ok", True):
                    return {"ok": False, "failed_step": idx, "step": step, **last_res}
            return {"ok": True, "steps_completed": completed, "last": last_res}

        return {"ok": False, "error": f"Unknown operation: {op}"}


def run_daemon(
    port: int,
    profile: str,
    headed: bool,
    channel: str | None,
    idle_timeout: int,
    cdp_url: str | None = None,
) -> None:
    controller = BrowserController(profile=profile, headed=headed, channel=channel, cdp_url=cdp_url)
    should_stop = False
    last_activity = time.monotonic()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802
            nonlocal should_stop, last_activity
            ok_auth, status_code, err_msg = validate_local_request(dict(self.headers.items()))
            if not ok_auth:
                self._send(status_code, {"ok": False, "error": err_msg})
                return
            last_activity = time.monotonic()
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length > 0 else b"{}"
                payload = json.loads(raw.decode("utf-8"))
                op = payload.get("op", "")
                params = payload.get("params", {})
                if op == "stop":
                    should_stop = True
                    self._send(200, {"ok": True, "message": "stopping"})
                    return
                res = controller.execute(op, params)
                self._send(200, res)
            except Exception as exc:
                self._send(
                    500,
                    {
                        "ok": False,
                        "error": str(exc),
                        "trace": traceback.format_exc(limit=3),
                    },
                )

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 15

    sf = state_file(port)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    sf.write_text(
        json.dumps({"pid": os.getpid(), "port": port, "profile": profile, "headed": headed}),
        encoding="utf-8",
    )

    try:
        while not should_stop:
            server.handle_request()
            if idle_timeout > 0 and (time.monotonic() - last_activity) > idle_timeout:
                break
    finally:
        try:
            server.server_close()
        except Exception:
            pass
        controller.close()
        try:
            sf.unlink(missing_ok=True)
        except Exception:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="snaptab background daemon")
    parser.add_argument("--port", type=int, default=19223)
    parser.add_argument("--profile", default="default")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--channel", default=None)
    parser.add_argument("--cdp", default=None)
    parser.add_argument("--idle-timeout", type=int, default=1800)
    args = parser.parse_args()
    run_daemon(args.port, args.profile, args.headed, args.channel, args.idle_timeout, cdp_url=args.cdp)


if __name__ == "__main__":
    main()
