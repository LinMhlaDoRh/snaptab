"""Unit tests for snaptab native web engine, desktop UIA helpers, and v0.3 CLI commands."""

from __future__ import annotations

from snaptab.cli import build_parser
from snaptab.desktop import DesktopController, _to_sendkeys, discover_installed_apps
from snaptab.web import (
    _vtt_to_text,
    format_native_read,
    format_native_search,
    grep_lines,
    html_to_clean_text,
    is_antibot_text,
)


def test_html_to_clean_text_strips_boilerplate() -> None:
    raw = """
    <html><head><title>SnapTab Docs</title><style>.x{color:red}</style></head>
    <body>
      <nav>Menu Home About</nav>
      <main><h1>Hello World</h1><p>Fast zero-token browser.</p><script>alert(1)</script></main>
      <footer>Copyright 2026</footer>
    </body></html>
    """
    title, text = html_to_clean_text(raw)
    assert title == "SnapTab Docs"
    assert "Hello World" in text
    assert "Fast zero-token browser." in text
    assert "Menu Home" not in text
    assert "alert(1)" not in text
    assert "Copyright" not in text


def test_grep_lines_with_context() -> None:
    sample = "line one\nalpha beta\ninvoice total: $42\nnext line\nend"
    out = grep_lines(sample, "invoice", context=1)
    assert "L2: alpha beta" in out
    assert "L3: invoice total: $42" in out
    assert "L4: next line" in out
    assert "L1:" not in out


def test_antibot_detection() -> None:
    assert is_antibot_text("Please Prove your humanity to continue")
    assert is_antibot_text("Attention Required! | Cloudflare")
    assert not is_antibot_text("Welcome to SnapTab documentation.")


def test_vtt_to_text_deduplicates_captions() -> None:
    vtt = """WEBVTT

00:00:00.000 --> 00:00:02.000
Hello <b>world</b>

00:00:02.000 --> 00:00:04.000
Hello world

00:00:04.000 --> 00:00:06.000
Second line
"""
    assert _vtt_to_text(vtt) == "Hello world\nSecond line"


def test_format_native_read_and_search() -> None:
    read_out = format_native_read(
        {"ok": True, "source": "github-native", "title": "foo/bar", "url": "https://github.com/foo/bar", "text": "line1\ntarget match\nline3"},
        grep="target",
    )
    assert "[github-native] foo/bar" in read_out
    assert "L2: target match" in read_out
    assert "line1" not in read_out

    search_out = format_native_search(
        {"ok": True, "source": "hn-native", "items": [{"title": "SnapTab", "url": "https://example.com", "snippet": "fast"}]}
    )
    assert "[hn-native] 1 result(s)" in search_out
    assert "1. SnapTab | https://example.com" in search_out


def test_desktop_sendkeys_and_discovery() -> None:
    assert _to_sendkeys("Enter") == "{ENTER}"
    assert _to_sendkeys("Ctrl+S") == "^(s)"
    assert _to_sendkeys("Alt+F4") == "%{F4}"
    assert _to_sendkeys("Ctrl+Shift+P") == "^+(p)"

    ctrl = DesktopController()
    assert ctrl.execute("ping", {})["ok"] is True

    disc = discover_installed_apps(match="python", limit=10)
    assert disc["ok"] is True
    assert isinstance(disc["clis"], list)
    assert isinstance(disc["apps"], list)


def test_v03_cli_parser_commands() -> None:
    p = build_parser()
    assert p.parse_args(["go", "github", "--snap"]).cmd == "go"
    assert p.parse_args(["fetch", "/api/me.json", "--method", "POST", "--body", "{}"]).cmd == "fetch"
    r_args = p.parse_args(["read", "https://example.com", "--grep", "hello", "--subtitles"])
    assert r_args.grep == "hello" and r_args.subtitles is True
    assert p.parse_args(["app", "windows"]).app_cmd == "windows"
    assert p.parse_args(["app", "installed", "--match", "git"]).app_cmd == "installed"
    assert p.parse_args(["app", "snap", "Notepad", "--diff"]).diff is True
    assert p.parse_args(["app", "click", "3", "--window", "Notepad"]).app_cmd == "click"
    assert p.parse_args(["app", "fill", "2", "hello", "--submit"]).submit is True
    assert p.parse_args(["app", "keys", "Ctrl+S"]).keys == "Ctrl+S"
    assert p.parse_args(["app", "autostart", "--remove"]).remove is True
    assert p.parse_args(["app", "daemon", "--elevated"]).elevated is True
    u_args = p.parse_args(["upload", "demo.png", "--target", "#file-input"])
    assert u_args.cmd == "upload" and u_args.path == "demo.png" and u_args.target == "#file-input"
