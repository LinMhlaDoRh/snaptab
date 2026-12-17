"""Zero-dependency shared configuration and CDP discovery for fast CLI startup."""

from __future__ import annotations

import os
import urllib.request
from pathlib import Path

DEFAULT_PORT = int(os.environ.get("SNAPTAB_PORT", "19223"))
DEFAULT_ATTACH_PORT = int(os.environ.get("SNAPTAB_ATTACH_PORT", "19224"))
DEFAULT_BRIDGE_HTTP_PORT = int(os.environ.get("SNAPTAB_BRIDGE_HTTP_PORT", "19225"))
DEFAULT_BRIDGE_WS_PORT = int(os.environ.get("SNAPTAB_BRIDGE_WS_PORT", "19226"))
DEFAULT_DESKTOP_PORT = int(os.environ.get("SNAPTAB_DESKTOP_PORT", "19227"))
DEFAULT_PROFILE = os.environ.get("SNAPTAB_PROFILE", "default")

STATE_DIR = Path.home() / ".snaptab"
BUNDLED_EXTENSION_DIR = Path(__file__).resolve().parent / "extension"
BUNDLED_SKILL_DIR = Path(__file__).resolve().parent / "skill"
USER_EXTENSION_DIR = STATE_DIR / "extension"
EXTENSION_DIR = USER_EXTENSION_DIR if (USER_EXTENSION_DIR / "manifest.json").is_file() else BUNDLED_EXTENSION_DIR


def _cdp_alive(http_url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{http_url.rstrip('/')}/json/version", timeout=0.4) as resp:
            return resp.status == 200
    except Exception:
        return False


def discover_cdp_url(explicit: str | None = None, browser: str | None = None) -> str:
    """Resolve a live Chromium CDP endpoint (explicit, env, cdp-share, DevToolsActivePort, or 9222)."""
    if explicit:
        return explicit
    env_cdp = os.environ.get("SNAPTAB_CDP")
    if env_cdp and not browser:
        return env_cdp
    if not browser and _cdp_alive("http://127.0.0.1:9333"):
        return "http://127.0.0.1:9333"

    b = (browser or "").strip().lower()
    if b == "msedge":
        b = "edge"

    local_app = os.environ.get("LOCALAPPDATA", "")
    by_browser: dict[str, list[Path]] = {"chrome": [], "edge": [], "brave": []}
    if local_app:
        la = Path(local_app)
        by_browser["chrome"].append(la / "Google" / "Chrome" / "User Data" / "DevToolsActivePort")
        by_browser["edge"].append(la / "Microsoft" / "Edge" / "User Data" / "DevToolsActivePort")
        by_browser["brave"].append(la / "BraveSoftware" / "Brave-Browser" / "User Data" / "DevToolsActivePort")
    else:
        home = Path.home()
        by_browser["chrome"].extend([
            home / "Library" / "Application Support" / "Google" / "Chrome" / "DevToolsActivePort",
            home / ".config" / "google-chrome" / "DevToolsActivePort",
        ])
        by_browser["edge"].extend([
            home / "Library" / "Application Support" / "Microsoft Edge" / "DevToolsActivePort",
            home / ".config" / "microsoft-edge" / "DevToolsActivePort",
        ])
        by_browser["brave"].extend([
            home / "Library" / "Application Support" / "BraveSoftware" / "Brave-Browser" / "DevToolsActivePort",
            home / ".config" / "BraveSoftware" / "Brave-Browser" / "DevToolsActivePort",
        ])

    candidates = by_browser[b] if b in by_browser else (
        by_browser["chrome"] + by_browser["edge"] + by_browser["brave"]
    )
    for path in candidates:
        if path.is_file():
            try:
                lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if len(lines) >= 2 and lines[0].isdigit():
                    port_num, ws_path = lines[0], lines[1]
                    if _cdp_alive(f"http://127.0.0.1:{port_num}"):
                        return f"http://127.0.0.1:{port_num}"
                    return f"ws://127.0.0.1:{port_num}{ws_path}"
            except Exception:
                continue

    return "http://127.0.0.1:9222"
