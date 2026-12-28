"""Live, reproducible benchmark suite for SnapTab v0.7.1 (no mocks, real execution)."""

from __future__ import annotations

import http.server
import json
import os
import socket
import socketserver
import subprocess
import sys
import threading
import time
from typing import Any

from snaptab.web import read_generic_web


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _est_tokens(text: str) -> int:
    # Conservative ~4 chars/token approximation for English/DOM text
    return max(1, (len(text) + 3) // 4) if text else 0


def _run_cli(args: list[str], timeout: int = 45) -> tuple[int, float, str, str]:
    t0 = time.perf_counter()
    p = subprocess.run(
        [sys.executable, "-m", "snaptab.cli", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    ms = (time.perf_counter() - t0) * 1000.0
    return p.returncode, ms, p.stdout, p.stderr


def bench_live_sites() -> list[dict[str, Any]]:
    dport = str(_free_port())
    results: list[dict[str, Any]] = []
    targets = [
        ("Hacker News", "https://news.ycombinator.com/"),
        ("Wikipedia (Python)", "https://en.wikipedia.org/wiki/Python_(programming_language)"),
        ("GitHub (snaptab)", "https://github.com/LinMhlaDoRh/snaptab"),
    ]
    try:
        # Warm up daemon once so measurements reflect warm-pool latency
        _run_cli(["--port", dport, "open", "about:blank"])

        for label, url in targets:
            rc_open, open_ms, _, err = _run_cli(["--port", dport, "open", url])
            if rc_open != 0:
                results.append({"site": label, "error": err.strip()[:200]})
                continue

            _, _, raw_len_str, _ = _run_cli(["--port", dport, "eval", "document.documentElement.outerHTML.length"])
            raw_chars = int(raw_len_str.strip()) if raw_len_str.strip().isdigit() else 0
            raw_toks = max(1, (raw_chars + 3) // 4)

            _, min_ms, min_out, _ = _run_cli(["--port", dport, "snap", "--detail", "minimal"])
            _, vp_ms, vp_out, _ = _run_cli(["--port", dport, "snap", "--viewport-only"])
            _, vp_json_ms, vp_json, _ = _run_cli(["--port", dport, "--json", "snap", "--viewport-only"])
            seq = json.loads(vp_json).get("seq", 1) if vp_json.strip().startswith("{") else 1
            _, diff_ms, diff_out, _ = _run_cli(["--port", dport, "snap", "--viewport-only", "--since", str(seq)])

            min_toks = _est_tokens(min_out)
            vp_toks = _est_tokens(vp_out)
            diff_toks = _est_tokens(diff_out)
            results.append({
                "site": label,
                "url": url,
                "open_ms": round(open_ms, 1),
                "raw_html_chars": raw_chars,
                "raw_html_est_tokens": raw_toks,
                "minimal_chars": len(min_out),
                "minimal_est_tokens": min_toks,
                "minimal_ms": round(min_ms, 1),
                "minimal_reduction_pct": round((1 - min_toks / raw_toks) * 100, 2) if raw_toks else 0.0,
                "viewport_chars": len(vp_out),
                "viewport_est_tokens": vp_toks,
                "viewport_ms": round(vp_ms, 1),
                "viewport_reduction_pct": round((1 - vp_toks / raw_toks) * 100, 2) if raw_toks else 0.0,
                "delta_chars": len(diff_out),
                "delta_est_tokens": diff_toks,
                "delta_ms": round(diff_ms, 1),
                "delta_reduction_pct": round((1 - diff_toks / raw_toks) * 100, 2) if raw_toks else 0.0,
            })
    finally:
        _run_cli(["--port", dport, "stop"])
    return results


def bench_toon_25_cards() -> dict[str, Any]:
    cards_html = "".join(
        f'<li class="product-card"><a href="/item/{i}">Wireless Mechanical Keyboard Model {i}</a>'
        f'<span> ${49 + i}.99 | 4.{i % 10} stars | In Stock</span></li>'
        for i in range(1, 26)
    )
    html = f"<!doctype html><html><head><title>25-Product Catalog</title></head><body><main><ul id='products'>{cards_html}</ul></main></body></html>".encode()

    class GridHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv = socketserver.TCPServer(("127.0.0.1", 0), GridHandler)
    hport = srv.server_address[1]
    dport = str(_free_port())
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        _run_cli(["--port", dport, "open", f"http://127.0.0.1:{hport}/"])
        _, all_ms, all_out, _ = _run_cli(["--port", dport, "snap", "--all"])
        _, toon_ms, toon_out, _ = _run_cli(["--port", dport, "snap"])
        raw_toks = _est_tokens(html.decode())
        all_toks = _est_tokens(all_out)
        toon_toks = _est_tokens(toon_out)
        return {
            "raw_html_chars": len(html),
            "raw_html_est_tokens": raw_toks,
            "unfolded_ref_chars": len(all_out),
            "unfolded_ref_est_tokens": all_toks,
            "unfolded_ms": round(all_ms, 1),
            "toon_folded_chars": len(toon_out),
            "toon_folded_est_tokens": toon_toks,
            "toon_ms": round(toon_ms, 1),
            "toon_vs_raw_pct": round((1 - toon_toks / raw_toks) * 100, 2),
            "toon_vs_unfolded_pct": round((1 - toon_toks / all_toks) * 100, 2),
        }
    finally:
        _run_cli(["--port", dport, "stop"])
        srv.shutdown()


def bench_tier0_and_304() -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, url in [
        ("github_read", "https://github.com/LinMhlaDoRh/snaptab"),
        ("hn_read", "https://news.ycombinator.com/item?id=1"),
        ("arxiv_read", "https://arxiv.org/abs/2303.08774"),
    ]:
        rc, ms, stdout, _ = _run_cli(["read", url, "--full", "--max-chars", "2000"])
        out[name] = {"rc": rc, "ms": round(ms, 1), "chars": len(stdout), "est_tokens": _est_tokens(stdout)}

    # Repeat ArXiv read hits 60s zero-network TTL cache
    rc_ttl, ms_ttl, stdout_ttl, _ = _run_cli(["read", "https://arxiv.org/abs/2303.08774"])
    out["arxiv_ttl_cache_hit"] = {
        "rc": rc_ttl,
        "ms": round(ms_ttl, 1),
        "chars": len(stdout_ttl),
        "est_tokens": _est_tokens(stdout_ttl),
        "unchanged": "UNCHANGED #" in stdout_ttl,
    }

    # Live local SSR __NEXT_DATA__ + ETag 304 Not Modified
    ssr_html = (
        '<html><head><title>SSR Store</title>'
        '<script id="__NEXT_DATA__" type="application/json">'
        '{"buildId":"v060","props":{"pageProps":{"items":['
        + ",".join(f'{{"id":{i},"name":"Item {i}","price":{10+i}}}' for i in range(1, 21))
        + ']}}}</script></head><body><div id="__next"></div></body></html>'
    ).encode()
    etag = '"bench-etag-060"'

    class SSRBenchHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("ETag", etag)
            self.send_header("Content-Length", str(len(ssr_html)))
            self.end_headers()
            self.wfile.write(ssr_html)

    srv = socketserver.TCPServer(("127.0.0.1", 0), SSRBenchHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        u = f"http://127.0.0.1:{port}/store"
        t0 = time.perf_counter()
        r1 = read_generic_web(u)
        ms1 = (time.perf_counter() - t0) * 1000.0
        t1 = time.perf_counter()
        r2 = read_generic_web(u)
        ms2 = (time.perf_counter() - t1) * 1000.0
        out["ssr_200_vs_304"] = {
            "first_source": r1.get("source"),
            "first_ms": round(ms1, 2),
            "second_source": r2.get("source"),
            "second_not_modified": bool(r2.get("not_modified")),
            "second_ms": round(ms2, 2),
        }
    finally:
        srv.shutdown()
    return out


def bench_desktop_traverse_and_open() -> dict[str, Any]:
    """Live Windows UIA ability benchmark: discover -> launch calc -> windows -> snap -> click --diff -> close."""
    if os.name != "nt":
        return {"skipped": "Windows-only"}

    steps: list[dict[str, Any]] = []
    total_toks = 0
    total_ms = 0.0

    def _rec(name: str, args: list[str]) -> tuple[int, str]:
        nonlocal total_toks, total_ms
        rc, ms, out, err = _run_cli(args)
        toks = _est_tokens(out)
        total_toks += toks
        total_ms += ms
        steps.append({
            "step": name,
            "rc": rc,
            "ms": round(ms, 1),
            "chars": len(out),
            "est_tokens": toks,
        })
        return rc, out

    _rec("app installed --match calc", ["app", "installed", "--match", "calc", "--limit", "5"])
    _rec("app launch calc", ["app", "launch", "calc"])
    time.sleep(1.5)
    try:
        _rec("app windows", ["app", "windows"])
        rc_snap, snap_out = _rec("app snap Calculator --limit 25", ["app", "snap", "Calculator", "--limit", "25"])
        # Click "Five" or "5" if present, else fall back to diffing snap
        if rc_snap == 0 and ("Five" in snap_out or '"5"' in snap_out):
            target = "Five" if "Five" in snap_out else "5"
            _rec(f"app click {target} --window Calculator --diff", ["app", "click", target, "--window", "Calculator", "--diff"])
        else:
            _rec("app snap Calculator --diff", ["app", "snap", "Calculator", "--limit", "25", "--diff"])
    finally:
        _rec("app close Calculator", ["app", "close", "Calculator"])

    return {
        "steps": steps,
        "total_ms": round(total_ms, 1),
        "total_est_tokens": total_toks,
    }


def bench_browser_search_newtab_and_reuse() -> dict[str, Any]:
    """Live browser ability benchmarks: (1) search on open page, (2) open new tab & search, (3) reuse open tab via `go`."""
    dport = str(_free_port())
    workflows: dict[str, Any] = {}

    def _run_wf(actions: list[tuple[str, list[str]]]) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        tot_tok = 0
        tot_ms = 0.0
        for label, cmd in actions:
            rc, ms, out, err = _run_cli(["--port", dport, *cmd])
            tok = _est_tokens(out)
            tot_tok += tok
            tot_ms += ms
            steps.append({"step": label, "rc": rc, "ms": round(ms, 1), "chars": len(out), "est_tokens": tok})
        return {"steps": steps, "total_ms": round(tot_ms, 1), "total_est_tokens": tot_tok}

    try:
        # Warm daemon
        _run_cli(["--port", dport, "open", "about:blank"])

        # Workflow A: Search on a live browser page (Wikipedia)
        workflows["search_on_browser"] = _run_wf([
            ("open wikipedia", ["open", "https://en.wikipedia.org/wiki/Main_Page"]),
            ("snap --only inputs", ["snap", "--only", "inputs", "--limit", "10"]),
            ("fill search + submit", ["fill", 'input[name="search"]', "Playwright", "--submit", "--settle"]),
            ("grep result", ["grep", "Playwright", "--max-matches", "5"]),
        ])

        # Workflow B: Open a new tab and search (Hacker News + grep)
        workflows["newtab_and_search"] = _run_wf([
            ("newtab hn", ["newtab", "https://news.ycombinator.com/"]),
            ("snap --detail minimal", ["snap", "--detail", "minimal"]),
            ("grep Show HN", ["grep", "points", "--max-matches", "5"]),
        ])

        # Workflow C: Reuse already-opened tab via `go` + lossless delta
        workflows["reuse_opened_tab"] = _run_wf([
            ("tabs", ["tabs"]),
            ("go wikipedia --snap", ["go", "wikipedia", "--snap", "--limit", "15"]),
            ("snap --diff", ["snap", "--limit", "15", "--diff"]),
        ])
    finally:
        _run_cli(["--port", dport, "stop"])

    return workflows


def bench_action_cache_replay() -> dict[str, Any]:
    """Live Playwright benchmark: cold snap+click vs 0-token warm replay vs self-healed replay."""
    html_v1 = b"""<!doctype html><html><head><title>Checkout v1</title></head><body><main>
      <input id="q1" name="query" placeholder="Search items">
      <button id="buy-v1" data-testid="buy-v1" type="button" onclick="document.getElementById('out').textContent='BOUGHT:'+document.getElementById('q1').value">Buy Now</button>
      <div id="out">IDLE</div></main></body></html>"""
    html_v2 = b"""<!doctype html><html><head><title>Checkout v2</title></head><body><main>
      <input id="q2" name="query" placeholder="Search items">
      <button id="buy-v2" data-testid="buy-v2" type="button" onclick="document.getElementById('out').textContent='HEALED:'+document.getElementById('q2').value">Buy Now</button>
      <div id="out">IDLE</div></main></body></html>"""
    ver = {"v": 1}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            b = html_v1 if ver["v"] == 1 else html_v2
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

    srv = socketserver.TCPServer(("127.0.0.1", 0), H)
    hport = srv.server_address[1]
    dport = str(_free_port())
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    intent = f"bench-buy-{hport}"
    try:
        _run_cli(["--port", dport, "open", f"http://127.0.0.1:{hport}/item/1"])
        # Cold path: snap + click --cache-as
        _, snap_ms, snap_out, _ = _run_cli(["--port", dport, "snap"])
        _, cold_ms, cold_out, _ = _run_cli(["--port", dport, "click", "2", "--cache-as", intent])
        cold_toks = _est_tokens(snap_out) + _est_tokens(cold_out)

        # Warm path (no snap needed!): replay on /item/2
        _run_cli(["--port", dport, "open", f"http://127.0.0.1:{hport}/item/2"])
        rc_w, warm_ms, warm_out, _ = _run_cli(["--port", dport, "replay", intent])
        warm_toks = _est_tokens(warm_out)

        # Self-heal path after DOM redesign (v2)
        ver["v"] = 2
        _run_cli(["--port", dport, "open", f"http://127.0.0.1:{hport}/item/3"])
        from snaptab import action_cache
        store = action_cache._load_store()
        for k, v in store.items():
            if v.get("intent") == intent:
                v["selectors"] = ["#buy-v1", '[data-testid="buy-v1"]']
        action_cache._save_store(store)
        rc_h, heal_ms, heal_out, _ = _run_cli(["--port", dport, "replay", intent])
        heal_toks = _est_tokens(heal_out)

        return {
            "cold_snap_plus_click_ms": round(snap_ms + cold_ms, 1),
            "cold_est_tokens": cold_toks,
            "warm_replay_rc": rc_w,
            "warm_replay_ms": round(warm_ms, 1),
            "warm_est_tokens": warm_toks,
            "warm_token_savings_pct": round((1 - warm_toks / cold_toks) * 100, 2) if cold_toks else 0.0,
            "self_heal_rc": rc_h,
            "self_heal_ms": round(heal_ms, 1),
            "self_heal_est_tokens": heal_toks,
        }
    finally:
        _run_cli(["cache", "clear", "--intent", intent])
        _run_cli(["--port", dport, "stop"])
        srv.shutdown()


def main() -> None:
    report = {
        "live_sites": bench_live_sites(),
        "toon_25_cards": bench_toon_25_cards(),
        "tier0_and_304": bench_tier0_and_304(),
        "action_cache_replay": bench_action_cache_replay(),
        "browser_workflows": bench_browser_search_newtab_and_reuse(),
        "desktop_traverse_and_open": bench_desktop_traverse_and_open(),
    }
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
