"""Unit tests for compact CLI formatting helpers."""

from snaptab.cli import _format_snap, _short_text, _short_url


def test_short_url_strips_long_query():
    long_url = "https://login.example.com/auth/callback?token=" + ("a" * 300)
    short = _short_url(long_url, max_len=65)
    assert len(short) <= 65
    assert short.startswith("login.example.com/auth/callback")
    assert "aaaa" not in short


def test_short_text_truncates_cleanly():
    assert _short_text("hello\nworld", 20) == "hello world"
    assert _short_text("a" * 30, 10).endswith("…")
    assert len(_short_text("a" * 30, 10)) == 10


def test_format_snap_shorthands_and_diff_header():
    diff_data = {
        "diff": True,
        "shown": 1,
        "unchanged": 9,
        "title": "Dashboard",
        "url": "https://app.example.com/home",
        "items": [{"ref": 3, "tag": "button", "label": "Save"}],
    }
    out = _format_snap(diff_data)
    assert out.startswith("DIFF +1 (unchanged=9)")
    assert '[3] btn "Save"' in out
