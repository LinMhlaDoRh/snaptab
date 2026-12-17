"""Unit tests for DOM snapshot diffing."""

from snaptab.dom import compute_snap_diff


def test_diff_without_previous_returns_full():
    curr = {
        "ok": True,
        "url": "https://example.com",
        "title": "Example",
        "total_found": 2,
        "shown": 2,
        "items": [
            {"ref": 1, "tag": "button", "label": "Save"},
            {"ref": 2, "tag": "input", "label": "Title"},
        ],
    }
    res = compute_snap_diff(None, curr)
    assert res["diff"] is False
    assert len(res["items"]) == 2


def test_diff_same_url_returns_only_added_or_changed():
    prev = {
        "ok": True,
        "url": "https://example.com",
        "title": "Example",
        "total_found": 2,
        "shown": 2,
        "items": [
            {"ref": 1, "tag": "button", "label": "Save"},
            {"ref": 2, "tag": "input", "label": "Title"},
        ],
    }
    curr = {
        "ok": True,
        "url": "https://example.com",
        "title": "Example",
        "total_found": 3,
        "shown": 3,
        "items": [
            {"ref": 1, "tag": "button", "label": "Save"},
            {"ref": 2, "tag": "input", "label": "Title", "value": "Hello"},
            {"ref": 3, "tag": "button", "label": "Confirm"},
        ],
    }
    res = compute_snap_diff(prev, curr)
    assert res["diff"] is True
    assert res["unchanged"] == 1
    assert res["shown"] == 2
    assert [it["label"] for it in res["items"]] == ["Title", "Confirm"]


def test_diff_different_url_resets_to_full():
    prev = {"ok": True, "url": "https://a.com", "items": [{"ref": 1, "tag": "a", "label": "X"}]}
    curr = {"ok": True, "url": "https://b.com", "items": [{"ref": 1, "tag": "a", "label": "X"}]}
    res = compute_snap_diff(prev, curr)
    assert res["diff"] is False
    assert len(res["items"]) == 1
