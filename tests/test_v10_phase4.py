"""Real live integration tests for SnapTab v1.0.0 Phase 4 (no mocks)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from snaptab.config import STATE_DIR
from snaptab.daemon import BrowserController
from snaptab.desktop import DesktopController, LinuxAtSpiAdapter, MacOsAxAdapter, get_platform_adapter
from snaptab.dom import estimate_tokens
from snaptab.shadow_api import ShadowApiRecorder, scrub_headers


def test_playwright_live_shadow_api_recording_and_zero_dom_replay(tmp_path: Path) -> None:
    """Real Chromium E2E: capture internal JSON + GraphQL calls, scrub auth, and replay zero-DOM."""
    class _ApiHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/catalog":
                body = json.dumps({"items": [{"id": 1, "name": "Widget Pro", "price": 49}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            html = b"""<!doctype html><html><body><h1>Shadow API Test</h1>
            <script>
              fetch('/api/catalog', { headers: { 'Authorization': 'Bearer super-secret-jwt' } });
              fetch('/graphql', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'x-csrf-token': 'csrf-999' },
                body: JSON.stringify({ operationName: 'GetCatalog', query: '{ catalog { id } }' })
              });
            </script></body></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            if length:
                self.rfile.read(length)
            body = json.dumps({"data": {"catalog": [{"id": 1}]}}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = HTTPServer(("127.0.0.1", 0), _ApiHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    profile = f"pytest-p4-shadow-{port}"
    bc = BrowserController(profile=profile, headed=False)
    bc._shadow_apis = ShadowApiRecorder(store_path=tmp_path / "shadow_apis.json")
    try:
        res_open = bc.execute("open", {"url": f"http://127.0.0.1:{port}/"})
        assert res_open["ok"] is True
        bc.execute("wait", {"ms": 400})

        apis = bc.execute("shadow_apis", {"domain": "127.0.0.1"})
        assert apis["ok"] is True
        recipes = apis["recipes"]
        keys = [r["key"] for r in recipes]
        assert any("/api/catalog" in k for k in keys), f"Missing /api/catalog in {keys}"
        assert any("#GetCatalog" in k for k in keys), f"Missing GraphQL #GetCatalog in {keys}"

        # Verify sensitive auth/csrf headers were scrubbed to {{session:...}}
        raw_store = (tmp_path / "shadow_apis.json").read_text(encoding="utf-8")
        assert "super-secret-jwt" not in raw_store
        assert "csrf-999" not in raw_store
        assert "{{session:127.0.0.1}}" in raw_store

        # Zero-DOM direct HTTP replay of /api/catalog
        cat_key = next(k for k in keys if "/api/catalog" in k)
        rep = bc.execute("shadow_replay", {"key": cat_key})
        assert rep["ok"] is True
        assert rep["source"] == "shadow-api-replay"
        assert "Widget Pro" in rep["body"]
    finally:
        bc.close()
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(STATE_DIR / "profiles" / profile, ignore_errors=True)
        (STATE_DIR / f"ring-{profile}.sqlite").unlink(missing_ok=True)


def test_playwright_live_antibot_verdict_and_canvas_vision_crop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Real Chromium E2E: BLOCKED_ANTIBOT verdict + Canvas 2D fillText zero-vision hook + <=1280px crop."""
    class _PageHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/challenge":
                html = b"<!doctype html><html><head><title>Just a moment...</title></head><body><h1>Verify you are human</h1></body></html>"
            else:
                html = b"""<!doctype html><html><body>
                <canvas id="chart" width="1600" height="320" style="width:1600px;height:320px;border:1px solid #333;"></canvas>
                <script>
                  const ctx = document.getElementById('chart').getContext('2d');
                  ctx.font = '24px sans-serif';
                  ctx.fillText('Quarterly Revenue: $4.2M', 40, 80);
                </script></body></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv = HTTPServer(("127.0.0.1", 0), _PageHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    monkeypatch.setenv("SNAPTAB_CANVAS_HOOK", "1")
    profile = f"pytest-p4-vis-{port}"
    bc = BrowserController(profile=profile, headed=False)
    try:
        # 1. Explicit BLOCKED_ANTIBOT verdict
        blk = bc.execute("open", {"url": f"http://127.0.0.1:{port}/challenge"})
        assert blk["ok"] is False
        assert blk.get("code") == "BLOCKED_ANTIBOT"
        assert blk.get("blocked") is True

        # 2. Zero-vision Canvas 2D fillText recovery + <=1280px cropped screenshot
        ok_c = bc.execute("open", {"url": f"http://127.0.0.1:{port}/canvas"})
        assert ok_c["ok"] is True
        crop_path = tmp_path / "canvas_crop.png"
        vis = bc.execute("vision_crop", {"selector": "#chart", "path": str(crop_path), "max_edge": 1280})
        assert vis["ok"] is True
        assert vis["width"] <= 1280
        assert crop_path.is_file() and crop_path.stat().st_size > 200
        assert any("Quarterly Revenue: $4.2M" in str(t.get("text", "")) for t in vis.get("canvas_texts", []))
    finally:
        bc.close()
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(STATE_DIR / "profiles" / profile, ignore_errors=True)
        (STATE_DIR / f"ring-{profile}.sqlite").unlink(missing_ok=True)


def test_minimal_5_tool_mcp_server_live_stdio() -> None:
    """Spawn `python -m snaptab.mcp_server` over real stdio and verify <=5 tools, <2,000 schema tokens, and live tool call."""
    class _DocHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            html = b"<!doctype html><html><head><title>MCP Live Doc</title></head><body><main><p>SnapTab 5-tool MCP works end-to-end with ultra-low schema overhead.</p></main></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv = HTTPServer(("127.0.0.1", 0), _DocHandler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    proc = subprocess.Popen(
        [sys.executable, "-m", "snaptab.mcp_server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        # 1. initialize
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}) + "\n")
        proc.stdin.flush()
        init_res = json.loads(proc.stdout.readline())
        assert init_res["result"]["serverInfo"]["name"] == "snaptab"

        # 2. tools/list -> exactly 5 tools, < 2,000 schema tokens
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n")
        proc.stdin.flush()
        list_line = proc.stdout.readline()
        list_res = json.loads(list_line)
        tools = list_res["result"]["tools"]
        assert [t["name"] for t in tools] == ["see", "act", "state", "run", "vision"]
        schema_tokens = estimate_tokens(list_line)
        assert schema_tokens < 2000, f"5-tool MCP schema exceeded budget: {schema_tokens} tokens"

        # 3. tools/call -> live `see` read on local HTTP server
        proc.stdin.write(
            json.dumps({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "see", "arguments": {"op": "read", "url": f"http://127.0.0.1:{port}/"}},
            })
            + "\n"
        )
        proc.stdin.flush()
        call_res = json.loads(proc.stdout.readline())
        assert call_res["result"]["isError"] is False
        payload = json.loads(call_res["result"]["content"][0]["text"])
        assert payload["ok"] is True
        assert "ultra-low schema overhead" in payload["text"]
    finally:
        proc.stdin.close()
        proc.wait(timeout=5)
        srv.shutdown()
        srv.server_close()


def test_cross_platform_adapter_and_header_scrubbing() -> None:
    adapter = get_platform_adapter()
    if os.name == "nt":
        assert isinstance(adapter, DesktopController)
        assert adapter.platform_name == "nt"
        adapter.close()
    assert MacOsAxAdapter.platform_name == "darwin"
    assert LinuxAtSpiAdapter.platform_name == "linux"
    scrubbed = scrub_headers({"Authorization": "Bearer abc", "Cookie": "sid=123", "Accept": "application/json"}, "api.example")
    assert scrubbed["Authorization"] == "{{session:api.example}}"
    assert scrubbed["Cookie"] == "{{session:api.example}}"
    assert scrubbed["Accept"] == "application/json"
