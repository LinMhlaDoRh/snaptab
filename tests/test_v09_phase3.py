"""Real live integration tests & exit gates for SnapTab v0.9.0 Phase 3 (no mocks)."""

from __future__ import annotations

import shutil
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from snaptab import action_cache
from snaptab.cli import _format_snap
from snaptab.config import STATE_DIR
from snaptab.daemon import BrowserController
from snaptab.dom import SnapRingBuffer, compute_snap_diff, diff_toon_blocks, estimate_tokens
from snaptab.macros import run_macro_trace_jit


def test_playwright_live_closed_shadow_oopif_clickable_div_and_f6_occlusion() -> None:
    """Real Chromium E2E: closed Shadow DOM, cross-origin OOPIF, clickable div, and F6-F8 occlusion."""
    # Server 2: genuine cross-origin iframe on a different port
    class _FrameHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            html = (
                "<!doctype html><html><body>"
                "<button id='oopif-btn' onclick=\"document.body.dataset.oopifClicked='yes';this.textContent='OOPIF Done'\">Cross Origin Pay</button>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv_frame = HTTPServer(("127.0.0.1", 0), _FrameHandler)
    port_frame = srv_frame.server_address[1]
    threading.Thread(target=srv_frame.serve_forever, daemon=True).start()

    # Server 1: main page with closed shadow root, cross-origin iframe, clickable div, and occluded button
    class _MainHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            html = f"""<!doctype html><html><body>
            <h1>Phase 3 Deep Perception</h1>
            <div id="custom-div" style="cursor:pointer;display:inline-block;padding:8px;" onclick="window.__divHit=true">Custom Div Trigger</div>
            <div style="position:relative;width:160px;height:40px;margin-top:8px;">
              <button id="buried-btn" style="position:absolute;inset:0;width:160px;height:40px;">Buried Under Overlay</button>
              <div id="blocker" style="position:absolute;inset:0;background:rgba(0,0,0,0.8);z-index:10;"></div>
            </div>
            <div id="closed-host" style="margin-top:12px;"></div>
            <iframe src="http://127.0.0.1:{port_frame}/frame" style="width:260px;height:80px;margin-top:12px;"></iframe>
            <script>
              const host = document.getElementById('closed-host');
              const closed = host.attachShadow({{ mode: 'closed' }});
              const b = document.createElement('button');
              b.textContent = 'Secret Shadow Action';
              b.onclick = () => {{ window.__closedShadowHit = true; b.textContent = 'Shadow Clicked'; }};
              closed.appendChild(b);
            </script>
            </body></html>""".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv_main = HTTPServer(("127.0.0.1", 0), _MainHandler)
    port_main = srv_main.server_address[1]
    threading.Thread(target=srv_main.serve_forever, daemon=True).start()

    profile = f"pytest-p3-{port_main}"
    bc = BrowserController(profile=profile, headed=False)
    try:
        res_open = bc.execute("open", {"url": f"http://127.0.0.1:{port_main}/"})
        assert res_open["ok"] is True
        bc.execute("wait", {"ms": 400})

        snap = bc.execute("snap", {"limit": 50})
        assert snap["ok"] is True
        items = snap.get("items") or []
        labels = [str(it.get("label") or "") for it in items]

        # 1. Clickable <div> detected
        assert any("Custom Div Trigger" in lbl for lbl in labels), f"Missing clickable div in {items}"

        # 2. F6-F8 occlusion filtered out the buried button
        assert not any("Buried Under Overlay" in lbl for lbl in labels), f"Occluded button leaked: {items}"

        # 3. Closed Shadow DOM button rescued as n<backendNodeId> and clickable via CDP!
        closed_item = next((it for it in items if it.get("shadow") == "closed" and "Secret Shadow Action" in str(it.get("label", ""))), None)
        assert closed_item is not None, f"Closed shadow button not rescued: {items}"
        assert str(closed_item["ref"]).startswith("n")
        clk_closed = bc.execute("click", {"target": closed_item["ref"]})
        assert clk_closed["ok"] is True and clk_closed.get("method") == "cdp-closed-shadow"
        ev_closed = bc.execute("eval", {"js": "!!window.__closedShadowHit"})
        assert ev_closed["result"] is True

        # 4. Cross-origin OOPIF button discovered and clickable!
        oopif_item = next((it for it in items if it.get("oopif") and "Cross Origin Pay" in str(it.get("label", ""))), None)
        assert oopif_item is not None, f"Cross-origin OOPIF button not found: {items}"
        clk_oopif = bc.execute("click", {"target": f"@{oopif_item['ref']}"})
        assert clk_oopif["ok"] is True
        # Verify the click actually mutated DOM inside the cross-origin iframe
        frame_hit = any(
            fr.evaluate("() => document.body && document.body.dataset.oopifClicked === 'yes'")
            for fr in bc.page.frames[1:]
            if f":{port_frame}" in (fr.url or "")
        )
        assert frame_hit is True
    finally:
        bc.close()
        srv_main.shutdown()
        srv_main.server_close()
        srv_frame.shutdown()
        srv_frame.server_close()
        shutil.rmtree(STATE_DIR / "profiles" / profile, ignore_errors=True)
        (STATE_DIR / f"ring-{profile}.sqlite").unlink(missing_ok=True)


def test_sqlite_wal_ring_buffer_persists_across_restart(tmp_path: Path) -> None:
    db_file = tmp_path / "ring.sqlite"
    r1 = SnapRingBuffer(maxlen=32, db_path=db_file)
    snap1 = {
        "url": "https://shop.example/cart",
        "title": "Cart",
        "items": [
            {"ref": 1, "tag": "button", "label": "Checkout"},
            {"ref": 2, "tag": "button", "label": "Remove Item"},
        ],
    }
    seq1, _ = r1.record("tab:0", snap1)
    assert seq1 == 1

    # Simulate daemon restart with brand-new SnapRingBuffer pointed at the same SQLite WAL
    r2 = SnapRingBuffer(maxlen=32, db_path=db_file)
    snap2 = {
        "url": "https://shop.example/cart",
        "title": "Cart",
        "items": [
            {"ref": 1, "tag": "button", "label": "Checkout"},
            {"ref": 2, "tag": "button", "label": "Apply Promo"},
        ],
    }
    seq2, _ = r2.record("tab:0", snap2)
    assert seq2 == 2
    diff = r2.diff_from("tab:0", snap2)
    assert diff["diff"] is True
    assert diff["unchanged"] == 1
    assert [it["label"] for it in diff["items"]] == ["Apply Promo"]
    assert any(rm["label"] == "Remove Item" for rm in diff.get("removed", []))


def test_key_anchored_toon_structural_diff_shift_and_mdl_fallback() -> None:
    def _make_catalog(start: int, count: int, price_override: dict[int, str] | None = None) -> str:
        po = price_override or {}
        lines = [f"products[{count}]{{ref,label,meta,href}}:"]
        for idx, pid in enumerate(range(start, start + count), 1):
            price = po.get(pid, f"${pid * 10}.00 | In Stock")
            lines.append(f"{idx},Product {pid},{price},https://shop.example/p/{pid}?utm_source=feed")
        return "\n".join(lines)

    full_1 = _make_catalog(1, 25)

    # 1. Single live price edit -> massive compression (>=75% smaller)
    full_edit = _make_catalog(1, 25, price_override={12: "$99.00 | Low Stock"})
    diffs_edit = diff_toon_blocks([full_1], [full_edit])
    assert len(diffs_edit) == 1
    assert "TOON_DIFF products" in diffs_edit[0]
    assert "~@12:" in diffs_edit[0]
    assert len(diffs_edit[0]) < len(full_edit) * 0.25

    # 2. Infinite scroll shifting 7 rows (items 8..32) -> CopyRect SHIFT -7 + >=55% smaller
    full_scroll = _make_catalog(8, 25)
    diffs_scroll = diff_toon_blocks([full_1], [full_scroll])
    assert len(diffs_scroll) == 1
    assert "SHIFT -7 (18 rows)" in diffs_scroll[0]
    assert "-removed:" in diffs_scroll[0]
    assert len(diffs_scroll[0]) < len(full_scroll) * 0.45

    # 3. Page-2 full replacement (items 26..50) -> 85% MDL auto-fallback emits clean full TOON block
    full_page2 = _make_catalog(26, 25)
    diffs_p2 = diff_toon_blocks([full_1], [full_page2])
    assert diffs_p2 == [full_page2]


def test_script_aware_token_estimator_and_ci_budget_gate() -> None:
    # CJK 4,000 chars should be ~2,960 tokens (not 1,000 as naive len//4 would claim)
    cjk = "東京渋谷区" * 800
    assert len(cjk) == 4000
    est_cjk = estimate_tokens(cjk)
    assert est_cjk >= 2500

    # CI Token Budget Gate: 30-item compact snap must stay well below 350 tokens
    sample_snap = {
        "url": "https://example.com/search",
        "title": "Search",
        "seq": 1,
        "snap_id": "s1a2b3c4d",
        "total_found": 30,
        "shown": 30,
        "items": [{"ref": i, "tag": "a", "label": f"Result Item {i}"} for i in range(1, 31)],
    }
    rendered = _format_snap(sample_snap)
    assert estimate_tokens(rendered) < 350


def test_four_shape_pic_ab_absorption_and_trace_jit_macro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(action_cache, "ACTION_CACHE_PATH", tmp_path / "action_cache.json")
    url = "https://store.example/item/42"

    # Record Variant A and Variant B for the same intent -> both preserved in 4-shape PIC!
    action_cache.record_action(url, "add to cart", "click", ["#buy-vA"], meta={"tag": "button", "label": "Add to Cart"})
    action_cache.bump_hit(url, "add to cart", healed=True, new_selectors=["#buy-vB"], new_meta={"tag": "button", "label": "Add to Cart"})

    entry = action_cache.lookup_action(url, "add to cart")
    assert entry is not None
    assert len(entry["shapes"]) == 2
    assert "#buy-vA" in entry["selectors"] and "#buy-vB" in entry["selectors"]

    # Simulate alternating A/B runs via Trace-JIT macro runner -> 0 heals across 10 alternating runs!
    active_variant = {"sel": "#buy-vA"}

    def _dispatch(op: str, params: dict) -> dict:
        if op == "click":
            if params.get("target") == active_variant["sel"]:
                return {"ok": True, "clicked": params["target"]}
            return {"ok": False, "error": "not found"}
        if op == "assert":
            return {"ok": True, "asserted": True}
        return {"ok": True}

    steps = [{"op": "click", "intent": "add to cart", "assert": {"text_contains": "In Cart"}}]
    total_heals = 0
    total_pic_hits = 0
    for i in range(10):
        active_variant["sel"] = "#buy-vA" if i % 2 == 0 else "#buy-vB"
        res = run_macro_trace_jit(steps, _dispatch, current_url_fn=lambda: url)
        assert res["ok"] is True
        total_heals += res["heals"]
        total_pic_hits += res["pic_hits"]

    assert total_pic_hits == 10
    assert total_heals == 0  # 4-shape PIC absorbed 100% of A/B flips with ZERO heals!
