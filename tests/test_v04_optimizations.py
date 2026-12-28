"""Unit & QA regression tests for snaptab v0.4.0 / v0.5.0 speed & token optimizations."""

from __future__ import annotations

import asyncio
from pathlib import Path

from snaptab import cache
from snaptab.bridge import ExtensionBridge
from snaptab.cli import _format_snap, build_parser
from snaptab.daemon import BrowserController
from snaptab.dom import collapse_repeated_items


def test_collapse_preserves_distinct_three_word_buttons() -> None:
    """Never hide distinct options like Sign in with Google / GitHub / Apple."""
    items = [
        {"ref": 1, "tag": "button", "label": "Sign in with Google"},
        {"ref": 2, "tag": "button", "label": "Sign in with GitHub"},
        {"ref": 3, "tag": "button", "label": "Sign in with Apple"},
    ]
    out = collapse_repeated_items(items, threshold=3)
    assert len(out) == 3
    assert [i["label"] for i in out] == [
        "Sign in with Google",
        "Sign in with GitHub",
        "Sign in with Apple",
    ]


def test_collapse_groups_exact_duplicates_and_long_feed_buttons() -> None:
    items = [
        {"ref": 1, "tag": "input", "label": "Search"},
        {"ref": 2, "tag": "button", "label": "Add to cart"},
        {"ref": 3, "tag": "button", "label": "Add to cart"},
        {"ref": 4, "tag": "button", "label": "Add to cart"},
        {"ref": 5, "tag": "button", "label": "Open control menu for post by Alice"},
        {"ref": 6, "tag": "button", "label": "Open control menu for post by Bob"},
        {"ref": 7, "tag": "button", "label": "Open control menu for post by Carol"},
        {"ref": 8, "tag": "button", "label": "Open control menu for post by Dave"},
        {"ref": 9, "tag": "button", "label": "Post"},
    ]
    out = collapse_repeated_items(items, threshold=3)
    assert len(out) == 4
    assert out[0]["ref"] == 1
    assert out[1]["ref"] == 2 and out[1]["repeat_count"] == 3 and out[1]["repeat_refs"] == [3, 4]
    assert out[2]["ref"] == 5 and out[2]["repeat_count"] == 4 and out[2]["repeat_refs"] == [6, 7, 8]
    assert out[3]["ref"] == 9


def test_format_snap_bpe_clean_and_modal_tag() -> None:
    snap = {
        "ok": True,
        "modal": True,
        "title": "Compose",
        "url": "https://example.com/compose",
        "shown": 2,
        "total_found": 5,
        "items": [
            {"ref": 1, "tag": "button", "type": "button", "label": "Post"},
            {"ref": 2, "tag": "button", "label": "Add to cart", "repeat_count": 4, "repeat_refs": [3, 4, 5]},
        ],
    }
    txt = _format_snap(snap)
    assert txt.startswith("[modal] Compose")
    assert "btn[button]" not in txt
    assert '[1] btn "Post"' in txt
    assert "(+3 more: 3,4,5)" in txt


def test_cache_dedup_disk_spill_and_fresh_ttl(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(cache, "INDEX_PATH", tmp_path / "index.json")

    long_body = "SnapTab token optimization line.\n" * 40  # > 1200 chars
    first = cache.check_or_store(
        "read:https://example.com",
        long_body,
        max_chars=200,
        meta={"title": "Example", "url": "https://example.com", "source": "http-native"},
    )
    assert first["deduped"] is False
    assert first["cache_path"] is not None
    assert Path(first["cache_path"]).is_file()
    assert "full output saved to" in first["text"]

    fresh = cache.get_fresh_cached("read:https://example.com", ttl_seconds=60.0)
    assert fresh is not None
    assert fresh["fresh_ttl"] is True
    assert fresh["text"].startswith("UNCHANGED #")

    second = cache.check_or_store("read:https://example.com", long_body, max_chars=200)
    assert second["deduped"] is True
    assert second["text"].startswith("UNCHANGED #")

    forced = cache.check_or_store("read:https://example.com", long_body, max_chars=200, allow_dedup=False)
    assert forced["deduped"] is False


def test_daemon_has_resolve_locator_not_resolve_target() -> None:
    assert hasattr(BrowserController, "_resolve_locator")
    assert not hasattr(BrowserController, "_resolve_target")


def test_bridge_run_dispatches_each_step() -> None:
    """Real TCP WebSocket multi-step `run` dispatch against ExtensionBridge (no mocks)."""
    import json
    import socket
    import websockets

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        ws_port = int(s.getsockname()[1])

    async def _run() -> None:
        bridge = ExtensionBridge()
        seen_ops: list[str] = []

        async with websockets.serve(bridge.ws_handler, "127.0.0.1", ws_port):
            from snaptab.config import PINNED_EXTENSION_ID, get_auth_token

            async def _ext_client() -> None:
                async with websockets.connect(
                    f"ws://127.0.0.1:{ws_port}",
                    additional_headers={"Origin": f"chrome-extension://{PINNED_EXTENSION_ID}"},
                ) as ws:
                    await ws.send(json.dumps({"type": "hello", "browser": "chrome", "token": get_auth_token()}))
                    for _ in range(2):
                        raw = await asyncio.wait_for(ws.recv(), timeout=5)
                        msg = json.loads(raw)
                        seen_ops.append(msg["op"])
                        await ws.send(json.dumps({"id": msg["id"], "ok": True, "op": msg["op"], "items": [], "url": "https://example.com"}))

            task = asyncio.create_task(_ext_client())
            await asyncio.sleep(0.15)
            res = await bridge.dispatch(
                "run",
                {"steps": [{"op": "click", "target": "1"}, {"op": "snap", "diff": True}]},
            )
            await task
            assert res["ok"] is True
            assert res["steps_completed"] == 2
            assert seen_ops == ["click", "snap"]

    asyncio.run(_run())


def test_v04_cli_flags() -> None:
    p = build_parser()
    assert p.parse_args(["snap", "--all"]).all is True
    assert p.parse_args(["forms", "--all"]).all is True
    assert p.parse_args(["click", "1", "--settle", "--diff"]).settle is True
    assert p.parse_args(["fill", "1", "hi", "--settle"]).settle is True
    assert p.parse_args(["text", "--full"]).full is True
    assert p.parse_args(["read", "https://example.com", "--full"]).full is True
