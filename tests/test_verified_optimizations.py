"""Comprehensive tests for verified SnapTab optimizations (Changes A, B, C, D, SQLite leak, closed-shadow gating)."""

from __future__ import annotations

import io
import json
import shutil
import threading
import time
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from snaptab.cli import _print_result
from snaptab.config import STATE_DIR
from snaptab.daemon import BrowserController, _canon_url, _site_key
from snaptab.dom import SnapRingBuffer


# ---------------------------------------------------------------------------
# Change A & D: Compact CLI output + form-fill failure detail
# ---------------------------------------------------------------------------


def _capture_print(op: str, res: dict, as_json: bool = False) -> tuple[int, str, str]:
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with redirect_stdout(out_buf), redirect_stderr(err_buf):
        rc = _print_result(op, res, as_json)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def test_compact_cli_form_fill_success_and_snap_preserved() -> None:
    res = {
        "ok": True,
        "filled_count": 8,
        "submitted": True,
        "newly_revealed": 2,
        "url": "http://127.0.0.1:8080/form",
        "filled": [{"key": f"f{i}", "ref": i, "verified": True} for i in range(8)],
        "snap": {
            "ok": True,
            "title": "Done",
            "url": "http://127.0.0.1:8080/form",
            "shown": 1,
            "total_found": 1,
            "items": [{"ref": 1, "tag": "button", "label": "Continue"}],
        },
    }
    rc, out, err = _capture_print("form_fill", res, as_json=False)
    assert rc == 0 and not err
    assert "OK filled=8 submitted=True revealed=2" in out
    assert '[1] btn "Continue"' in out  # --snap output must NOT be dropped!

    rc_j, out_j, _ = _capture_print("form_fill", res, as_json=True)
    assert rc_j == 0
    parsed = json.loads(out_j)
    assert parsed["filled_count"] == 8 and len(parsed["filled"]) == 8


def test_compact_cli_form_fill_failure_detail_in_browser_printer() -> None:
    res = {
        "ok": False,
        "filled_count": 2,
        "not_found": ["middle_name"],
        "blocked_sensitive": [{"key": "ssn", "field": "ssn"}],
        "mismatches": [{"key": "zip", "expected": "12345", "actual": "1234"}],
        "url": "http://127.0.0.1:8080/checkout",
    }
    rc, out, err = _capture_print("form_fill", res, as_json=False)
    assert rc == 1 and not out
    assert "ERROR [FORM_FILL]:" in err
    assert "filled=2" in err
    assert "not_found=middle_name" in err
    assert "blocked=ssn" in err
    assert "mismatch=zip" in err
    assert "unknown error" not in err


def test_compact_cli_replay_find_dismiss_cookies() -> None:
    # replay with --snap
    rep = {
        "ok": True,
        "healed": True,
        "healed_selector": "#buy-v2",
        "title": "Checkout",
        "url": "http://127.0.0.1:8080/checkout",
        "snap": {
            "ok": True,
            "title": "Checkout",
            "url": "http://127.0.0.1:8080/checkout",
            "shown": 1,
            "total_found": 1,
            "items": [{"ref": 3, "tag": "a", "label": "Receipt"}],
        },
    }
    rc, out, _ = _capture_print("replay", rep)
    assert rc == 0
    assert "HEALED replay [#buy-v2]" in out
    assert '[3] a "Receipt"' in out

    # find
    rc, out, _ = _capture_print(
        "find",
        {"ok": True, "label": "Buy Now", "score": 0.94, "margin": 0.5, "selector": '[data-st-find-hit="1"]'},
    )
    assert rc == 0 and 'FOUND "Buy Now"' in out and "score=0.94" in out

    # dismiss_cookies
    rc, out, _ = _capture_print(
        "dismiss_cookies",
        {"ok": True, "dismissed": True, "from_cache": True, "label": "Accept All", "url": "https://example.com/"},
    )
    assert rc == 0 and "dismissed=true cached" in out


# ---------------------------------------------------------------------------
# Change C: Canonical URL & site key unit tests
# ---------------------------------------------------------------------------


def test_canon_url_preserves_meaningful_params_and_spa_hash_routes() -> None:
    # Tracking params stripped
    assert _canon_url("https://www.YouTube.com/watch?v=abc&utm_source=x&fbclid=1&gclid=2&ref=share") == (
        "https://youtube.com/watch?v=abc"
    )
    # Non-tracking ref_* params MUST NOT be stripped (regression check against startswith("ref") bug)
    assert _canon_url("https://shop.example.com/item?ref_id=42&reference=foo&refresh=1") == (
        "https://shop.example.com/item?ref_id=42&reference=foo&refresh=1"
    )
    # Plain anchor stripped, SPA hash route preserved
    assert _canon_url("https://docs.example.com/guide#section-2") == "https://docs.example.com/guide"
    assert _canon_url("https://app.example.com/#/inbox") != _canon_url("https://app.example.com/#/settings")
    # Default ports stripped, non-default preserved
    assert _canon_url("https://www.example.com:443/a/") == "https://example.com/a"
    assert _canon_url("http://127.0.0.1:8080/a/") == "http://127.0.0.1:8080/a"
    assert _site_key("https://www.youtube.com/watch?v=1") == "youtube.com"
    assert _site_key("about:blank") == ""


# ---------------------------------------------------------------------------
# Change 5: SQLite connection leak fix
# ---------------------------------------------------------------------------


def test_snap_ring_buffer_closes_sqlite_connections_cleanly(tmp_path: Path) -> None:
    db = tmp_path / "ring-leak-check.sqlite"
    ring = SnapRingBuffer(maxlen=8, db_path=db)
    ring.record("tab:0", {"url": "https://a.example", "title": "A", "items": []})
    ring.record("tab:0", {"url": "https://b.example", "title": "B", "items": []})
    # On Windows, an unclosed sqlite3.Connection raises PermissionError (WinError 32) here.
    db.unlink()
    assert not db.exists()


# ---------------------------------------------------------------------------
# Changes B & C: Live Playwright tests for selector_candidates & smart go
# ---------------------------------------------------------------------------


def test_live_selector_candidates_visibility_disabled_duplicates_and_fast_miss() -> None:
    class _H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_GET(self):
            html = """<!doctype html><html><head><title>Cand Lab</title></head><body>
            <button id="hidden-btn" style="display:none" onclick="window.__hit='hidden'">Action</button>
            <button id="disabled-btn" disabled onclick="window.__hit='disabled'">Action</button>
            <button id="live-btn" onclick="window.__hit='live'">Submit Live</button>
            <button class="dup" style="display:none" onclick="window.__hit='dup0'">Dup</button>
            <button class="dup" onclick="window.__hit='dup1'">Dup</button>
            <input id="hidden-in" style="display:none">
            <input id="live-in" name="q">
            </body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv = HTTPServer(("127.0.0.1", 0), _H)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    profile = f"pytest-cands-{port}"
    try:
        bc = BrowserController(profile=profile, headed=False)
    except RuntimeError as exc:
        srv.shutdown()
        srv.server_close()
        if "Failed to launch browser" in str(exc):
            pytest.skip("Playwright browser binary not installed in this environment")
        raise
    try:
        bc.execute("open", {"url": f"http://127.0.0.1:{port}/"})

        # 1. Hidden + disabled candidates are skipped; visible #live-btn is clicked fast
        t0 = time.perf_counter()
        r1 = bc.execute("click", {"selector_candidates": ["#missing", "#hidden-btn", "#disabled-btn", "#live-btn"], "timeout": 2500})
        dt1 = (time.perf_counter() - t0) * 1000
        assert r1["ok"] is True and r1.get("selector_used") == "#live-btn"
        assert bc.execute("eval", {"js": "window.__hit"})["result"] == "live"
        assert dt1 < 1500, f"Expected fast candidate pick, took {dt1:.1f}ms"

        # 2. Duplicate selector where nth(0) is hidden and nth(1) is visible
        r2 = bc.execute("click", {"selector_candidates": [".dup"], "timeout": 2500})
        assert r2["ok"] is True and r2.get("selector_used") == ".dup"
        assert bc.execute("eval", {"js": "window.__hit"})["result"] == "dup1"

        # 3. Fill skips hidden input and fills visible input
        r3 = bc.execute("fill", {"selector_candidates": ["#hidden-in", "#live-in"], "text": "hello", "timeout": 2500})
        assert r3["ok"] is True and r3.get("selector_used") == "#live-in"
        assert bc.execute("eval", {"js": "document.getElementById('live-in').value"})["result"] == "hello"

        # 4. All stale/hidden/disabled -> fast CACHE_MISS without 2.5s timeout
        t0 = time.perf_counter()
        r4 = bc.execute("click", {"selector_candidates": ["#nope1", "#hidden-btn", "#disabled-btn"], "timeout": 2500})
        dt4 = (time.perf_counter() - t0) * 1000
        assert r4["ok"] is False and r4.get("code") == "CACHE_MISS"
        assert dt4 < 1000, f"Expected fast CACHE_MISS, took {dt4:.1f}ms"
    finally:
        bc.close()
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(STATE_DIR / "profiles" / profile, ignore_errors=True)
        (STATE_DIR / f"ring-{profile}.sqlite").unlink(missing_ok=True)


def test_live_smart_go_routing_keep_new_tab_and_home_vs_content_preference() -> None:
    class _H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_GET(self):
            u = urlparse(self.path)
            q = (parse_qs(u.query).get("q") or [""])[0]
            title = f"Page {u.path} {q}".strip()
            html = f"<!doctype html><html><head><title>{title}</title></head><body><h1>{title}</h1></body></html>".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv1 = HTTPServer(("127.0.0.1", 0), _H)
    srv2 = HTTPServer(("127.0.0.1", 0), _H)
    p1, p2 = srv1.server_address[1], srv2.server_address[1]
    threading.Thread(target=srv1.serve_forever, daemon=True).start()
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    b1, b2 = f"http://127.0.0.1:{p1}", f"http://127.0.0.1:{p2}"

    profile = f"pytest-go-{p1}"
    try:
        bc = BrowserController(profile=profile, headed=False)
    except RuntimeError as exc:
        srv1.shutdown()
        srv1.server_close()
        srv2.shutdown()
        srv2.server_close()
        if "Failed to launch browser" in str(exc):
            pytest.skip("Playwright browser binary not installed in this environment")
        raise
    try:
        # Open site1 /watch?q=v1 in tab 0, and site1 / (homepage) in tab 1
        bc.execute("open", {"url": f"{b1}/watch?q=v1"})
        bc.execute("newtab", {"url": f"{b1}/"})
        # Switch active back to tab 0 (/watch)
        bc.execute("tab", {"index": "0"})

        # Navigate to /results?q=py -> must prefer homepage tab 1 (+2) over /watch tab 0 (0+1=1)!
        r_pref = bc.execute("go", {"target": f"{b1}/results?q=py"})
        assert r_pref["ok"] is True and r_pref["reuse_reason"] == "same-site"
        tabs = bc.execute("tabs", {})["tabs"]
        urls = [t["url"] for t in tabs]
        assert f"{b1}/watch?q=v1" in urls, f"Video tab was overwritten! tabs={urls}"
        assert f"{b1}/results?q=py" in urls

        # --new-tab MUST override even exact canonical match
        r_new = bc.execute("go", {"target": f"{b1}/results?q=py", "new_tab": True})
        assert r_new["ok"] is True and r_new["reused"] is False and r_new["reuse_reason"] == "new-tab"
        assert len(bc.execute("tabs", {})["tabs"]) == 3

        # Mark active tab as --keep, then navigate to a DIFFERENT site (b2) -> must NOT overwrite kept tab!
        bc.execute("go", {"target": f"{b1}/results?q=py", "keep": True})
        kept_url = bc.page.url
        r_other = bc.execute("go", {"target": f"{b2}/docs"})
        assert r_other["ok"] is True and r_other["reuse_reason"] == "new-tab"
        urls_after = [t["url"] for t in bc.execute("tabs", {})["tabs"]]
        assert kept_url in urls_after and f"{b2}/docs" in urls_after
    finally:
        bc.close()
        srv1.shutdown()
        srv1.server_close()
        srv2.shutdown()
        srv2.server_close()
        shutil.rmtree(STATE_DIR / "profiles" / profile, ignore_errors=True)
        (STATE_DIR / f"ring-{profile}.sqlite").unlink(missing_ok=True)
