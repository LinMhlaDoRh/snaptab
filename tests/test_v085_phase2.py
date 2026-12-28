"""Real live integration tests & exit-gate benchmarks for SnapTab v0.8.5 Phase 2 (no mocks)."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from snaptab.bloom import BloomFilter, is_tracker_domain
from snaptab.desktop import DesktopController
from snaptab.web import extract_ssr_and_jsonld, search_native


@pytest.mark.skipif(os.name != "nt", reason="Windows .NET UIA worker test")
def test_persistent_dotnet_uia_worker_live_under_160ms() -> None:
    """Exit Gate: Persistent .NET 10 UIA worker warm app snap < 160 ms + privacy clipboard."""
    dc = DesktopController()
    try:
        dc.execute("launch", {"target": "calc.exe"})
        time.sleep(1.5)

        # Warm up worker
        r1 = dc.execute("snap", {"window": "Calculator", "limit": 50})
        assert r1["ok"] is True
        assert r1.get("worker") == "dotnet-uia"
        assert r1["shown"] >= 10

        # Measure warm snap latency
        t0 = time.perf_counter()
        r2 = dc.execute("snap", {"window": "Calculator", "limit": 50})
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert r2["ok"] is True
        assert r2.get("worker") == "dotnet-uia"
        assert elapsed_ms < 160.0, f"Warm .NET UIA snap took {elapsed_ms:.1f} ms (expected <160 ms)"

        # Live click via persistent worker
        clk = dc.execute("click", {"window": "Calculator", "target": "Seven"})
        assert clk["ok"] is True
        assert clk.get("method") == "uia-invoke"

        # Privacy-flagged clipboard write (Win+V / Cloud Clipboard exclusion)
        cb = dc.execute("clipboard_secret", {"text": "snaptab-phase2-ephemeral"})
        assert cb["ok"] is True and cb.get("privacy_flags") is True
    finally:
        dc.execute("close", {"window": "Calculator"})
        dc.close()


def test_tier0_570kb_next_data_byte_slicer_under_50ms() -> None:
    """Exit Gate: 570 KB Next.js Pages Router fixture parsed in < 50 ms with reordered attrs."""
    pad = "<div>" + ("x" * 1000) + "</div>"
    payload = {
        "buildId": "prod-2026-xyz",
        "props": {"pageProps": {"title": "SnapTab Store", "items": [{"id": i, "price": 19.99} for i in range(50)]}},
    }
    html_doc = (
        "<!doctype html><html><head><title>Store</title></head><body>"
        + (pad * 550)
        + f'<script type="application/json" crossorigin="anonymous" id="__NEXT_DATA__">{json.dumps(payload)}</script>'
        + "</body></html>"
    )
    assert len(html_doc) >= 550_000

    t0 = time.perf_counter()
    res = extract_ssr_and_jsonld(html_doc)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res is not None
    assert res["kind"] == "next-data"
    assert res["build_id"] == "prod-2026-xyz"
    assert res["title"] == "SnapTab Store"
    assert elapsed_ms < 50.0, f"570KB __NEXT_DATA__ byte slicer took {elapsed_ms:.1f} ms"


def test_tier0_nextjs_app_router_rsc_flight_linear_parser() -> None:
    """Exit Gate: Multi-chunk self.__next_f.push([1, ...]) RSC Flight parsing in < 50 ms."""
    chunk1 = '1:I[1234,["chunks/main.js"],"default"]\n2:["$","title",null,{"children":"App Router Catalog"}]\n'
    chunk2 = '3:["$","main",null,{"children":[["$","h1",null,{"children":"Next.js 16 Flight Works"}],["$","p",null,{"children":"Zero browser RAM extraction"}]]}]\n'
    html_doc = (
        "<!doctype html><html><body><div id='root'></div>"
        f"<script>self.__next_f.push([1,{json.dumps(chunk1)}])</script>"
        f"<script>self.__next_f.push([1,{json.dumps(chunk2)}])</script>"
        "</body></html>"
    )

    t0 = time.perf_counter()
    res = extract_ssr_and_jsonld(html_doc)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res is not None
    assert res["kind"] == "rsc-flight"
    assert res["chunks"] == 2
    assert res["title"] == "App Router Catalog"
    assert "Next.js 16 Flight Works" in res["text"]
    assert "Zero browser RAM extraction" in res["text"]
    assert elapsed_ms < 50.0


def test_bloom_filter_sizing_and_tracker_domains() -> None:
    bf = BloomFilter(expected_items=10_000, fp_rate=0.001)
    assert bf.size_bytes <= 18_500  # ~17.55 KiB theoretical optimum
    keys = [f"https://site{i}.example/item/{i}" for i in range(2_000)]
    bf.update(keys)
    # Zero false negatives
    for k in keys:
        assert k in bf
    # Empirical false-positive rate well below 0.5%
    fps = sum(1 for i in range(2_000, 4_000) if f"https://unseen{i}.example/{i}" in bf)
    assert fps / 2_000 < 0.005

    assert is_tracker_domain("www.google-analytics.com") is True
    assert is_tracker_domain("cdn.doubleclick.net") is True
    assert is_tracker_domain("github.com") is False


def test_resilient_search_local_searxng_and_live_metasearch(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Real local SearXNG HTTP endpoint test
    class _SearxHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            body = json.dumps({
                "results": [
                    {"title": "Local SearXNG Hit", "url": "https://example.org/searx", "content": "Fast local result", "engine": "brave"},
                ]
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = HTTPServer(("127.0.0.1", 0), _SearxHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        monkeypatch.setenv("SNAPTAB_SEARXNG_URL", f"http://127.0.0.1:{port}")
        for k in ("BRAVE_API_KEY", "TAVILY_API_KEY", "SERPER_API_KEY", "EXA_API_KEY"):
            monkeypatch.delenv(k, raising=False)
        res = search_native("web", "snaptab test", limit=3)
        assert res["ok"] is True
        assert res["source"] == "searxng"
        assert res["items"][0]["url"] == "https://example.org/searx"
    finally:
        srv.shutdown()
        srv.server_close()

    # 2. Live keyless parallel metasearch (no API keys, no SearXNG)
    monkeypatch.delenv("SNAPTAB_SEARXNG_URL", raising=False)
    live = search_native("web", "Python programming language", limit=3)
    assert live["ok"] is True, f"Live keyless metasearch failed: {live}"
    assert len(live["items"]) >= 1
    assert live["items"][0]["url"].startswith("http")
