"""Unit tests for snaptab v0.4.0 speed & token optimizations."""

from __future__ import annotations

from pathlib import Path

from snaptab import cache
from snaptab.cli import _format_snap, build_parser
from snaptab.dom import collapse_repeated_items


def test_collapse_repeated_items_groups_feed_buttons() -> None:
    items = [
        {"ref": 1, "tag": "input", "label": "Search"},
        {"ref": 2, "tag": "button", "label": "Hide post by Alice"},
        {"ref": 3, "tag": "button", "label": "Hide post by Bob"},
        {"ref": 4, "tag": "button", "label": "Hide post by Carol"},
        {"ref": 5, "tag": "button", "label": "Hide post by Dave"},
        {"ref": 6, "tag": "button", "label": "Post"},
    ]
    out = collapse_repeated_items(items, threshold=3)
    assert len(out) == 3
    assert out[0]["ref"] == 1
    assert out[1]["ref"] == 2
    assert out[1]["repeat_count"] == 4
    assert out[1]["repeat_refs"] == [3, 4, 5]
    assert out[2]["ref"] == 6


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
            {"ref": 2, "tag": "button", "label": "Hide post by Alice", "repeat_count": 4, "repeat_refs": [3, 4, 5]},
        ],
    }
    txt = _format_snap(snap)
    assert txt.startswith("[modal] Compose")
    assert "btn[button]" not in txt
    assert '[1] btn "Post"' in txt
    assert "(+3 more: 3,4,5)" in txt


def test_cache_dedup_and_disk_spill(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(cache, "INDEX_PATH", tmp_path / "index.json")

    long_body = "SnapTab token optimization line.\n" * 40  # > 1200 chars
    first = cache.check_or_store("read:https://example.com", long_body, max_chars=200)
    assert first["deduped"] is False
    assert first["cache_path"] is not None
    assert Path(first["cache_path"]).is_file()
    assert "full output saved to" in first["text"]

    second = cache.check_or_store("read:https://example.com", long_body, max_chars=200)
    assert second["deduped"] is True
    assert second["text"].startswith("UNCHANGED #")

    forced = cache.check_or_store("read:https://example.com", long_body, max_chars=200, allow_dedup=False)
    assert forced["deduped"] is False


def test_v04_cli_flags() -> None:
    p = build_parser()
    assert p.parse_args(["snap", "--all"]).all is True
    assert p.parse_args(["forms", "--all"]).all is True
    assert p.parse_args(["click", "1", "--settle", "--diff"]).settle is True
    assert p.parse_args(["fill", "1", "hi", "--settle"]).settle is True
    assert p.parse_args(["text", "--full"]).full is True
    assert p.parse_args(["read", "https://example.com", "--full"]).full is True
