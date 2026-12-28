"""One-command setup installer for SnapTab extension assets and AI agent skills."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from snaptab.config import (
    BUNDLED_EXTENSION_DIR,
    BUNDLED_SKILL_DIR,
    NATIVE_HOST_NAME,
    PINNED_EXTENSION_ID,
    STATE_DIR,
    USER_EXTENSION_DIR,
)


def _copy_dir_files(src: Path, dst: Path) -> list[str]:
    copied: list[str] = []
    if not src.is_dir():
        return copied
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.is_file():
            shutil.copy2(item, dst / item.name)
            copied.append(str(dst / item.name))
    return copied


def _validate_extension_dir(ext_dir: Path) -> dict[str, Any]:
    manifest_path = ext_dir / "manifest.json"
    bg_path = ext_dir / "background.js"
    if not manifest_path.is_file() or not bg_path.is_file():
        return {"valid": False, "error": f"Missing manifest.json or background.js in {ext_dir}"}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"valid": False, "error": f"Invalid manifest.json: {exc}"}
    return {
        "valid": data.get("manifest_version") == 3,
        "name": data.get("name", ""),
        "version": data.get("version", ""),
    }


def _open_folder(path: Path) -> bool:
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
            return True
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        if shutil.which(opener):
            subprocess.Popen([opener, str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
    except Exception:
        pass
    return False


def install_native_messaging_host() -> dict[str, Any]:
    """Install and register the com.snaptab.bridge Native Messaging host manifest."""
    nm_dir = STATE_DIR / "native-messaging"
    nm_dir.mkdir(parents=True, exist_ok=True)

    if os.name == "nt":
        launcher = nm_dir / "snaptab-native-host.bat"
        launcher.write_text(f'@echo off\r\n"{sys.executable}" -m snaptab.native_host %*\r\n', encoding="utf-8")
    else:
        launcher = nm_dir / "snaptab-native-host.sh"
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m snaptab.native_host "$@"\n', encoding="utf-8")
        try:
            os.chmod(launcher, 0o700)
        except OSError:
            pass

    manifest = {
        "name": NATIVE_HOST_NAME,
        "description": "SnapTab Bridge Native Messaging Host (pinned extension transport)",
        "path": str(launcher),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{PINNED_EXTENSION_ID}/"],
    }
    manifest_path = nm_dir / f"{NATIVE_HOST_NAME}.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    registered: list[str] = []
    if os.name == "nt":
        try:
            import winreg

            reg_paths = [
                rf"Software\Google\Chrome\NativeMessagingHosts\{NATIVE_HOST_NAME}",
                rf"Software\Microsoft\Edge\NativeMessagingHosts\{NATIVE_HOST_NAME}",
                rf"Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\{NATIVE_HOST_NAME}",
            ]
            for rpath in reg_paths:
                try:
                    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rpath) as key:
                        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))
                    registered.append(f"HKCU\\{rpath}")
                except OSError:
                    pass
        except Exception:
            pass
    else:
        home = Path.home()
        if sys.platform == "darwin":
            dirs = [
                home / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "Microsoft Edge" / "NativeMessagingHosts",
                home / "Library" / "Application Support" / "BraveSoftware" / "Brave-Browser" / "NativeMessagingHosts",
            ]
        else:
            dirs = [
                home / ".config" / "google-chrome" / "NativeMessagingHosts",
                home / ".config" / "microsoft-edge" / "NativeMessagingHosts",
                home / ".config" / "BraveSoftware" / "Brave-Browser" / "NativeMessagingHosts",
                home / ".config" / "chromium" / "NativeMessagingHosts",
            ]
        for d in dirs:
            if d.parent.is_dir():
                d.mkdir(parents=True, exist_ok=True)
                dst = d / f"{NATIVE_HOST_NAME}.json"
                shutil.copy2(manifest_path, dst)
                registered.append(str(dst))

    return {
        "ok": manifest_path.is_file(),
        "name": NATIVE_HOST_NAME,
        "manifest": str(manifest_path),
        "launcher": str(launcher),
        "extension_id": PINNED_EXTENSION_ID,
        "registered": registered,
    }


def run_setup(ensure_bridge_fn: Any = None, open_folder: bool = False) -> dict[str, Any]:
    home = Path.home()
    ext_files = _copy_dir_files(BUNDLED_EXTENSION_DIR, USER_EXTENSION_DIR)
    ext_check = _validate_extension_dir(USER_EXTENSION_DIR)
    nm_info = install_native_messaging_host()
    shim_path = None
    if os.name == "nt":
        try:
            from snaptab.shim import build_cli_shim

            sp = build_cli_shim(force=False)
            shim_path = str(sp) if sp else None
        except Exception:
            shim_path = None

    skill_src = BUNDLED_SKILL_DIR / "SKILL.md"
    installed_skills: list[str] = []

    always_targets = [
        home / ".agents" / "skills" / "snaptab" / "SKILL.md",
    ]
    optional_agent_roots = [
        (home / ".gemini" / "config", home / ".gemini" / "config" / "skills" / "snaptab" / "SKILL.md"),
        (home / ".claude", home / ".claude" / "skills" / "snaptab" / "SKILL.md"),
        (home / ".cursor", home / ".cursor" / "skills" / "snaptab" / "SKILL.md"),
        (home / ".gemini", home / ".gemini" / "skills" / "snaptab" / "SKILL.md"),
        (home / ".codex", home / ".codex" / "skills" / "snaptab" / "SKILL.md"),
        (home / ".copilot", home / ".copilot" / "skills" / "snaptab" / "SKILL.md"),
    ]
    targets = list(always_targets)
    for root, target in optional_agent_roots:
        if root.is_dir():
            targets.append(target)

    if skill_src.is_file():
        for dst in targets:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(skill_src, dst)
            installed_skills.append(str(dst))

    opened = _open_folder(USER_EXTENSION_DIR) if open_folder else False
    bridge_info = ensure_bridge_fn() if ensure_bridge_fn else None
    return {
        "ok": bool(ext_check.get("valid", False)),
        "extension_dir": str(USER_EXTENSION_DIR),
        "extension_files": ext_files,
        "extension_check": ext_check,
        "native_messaging": nm_info,
        "cli_shim": shim_path,
        "opened_folder": opened,
        "skills": installed_skills,
        "bridge": bridge_info or {"ok": False},
    }
