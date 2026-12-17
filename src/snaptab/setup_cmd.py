"""One-command setup installer for SnapTab extension assets and AI agent skills."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from snaptab.config import (
    BUNDLED_EXTENSION_DIR,
    BUNDLED_SKILL_DIR,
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


def run_setup(ensure_bridge_fn: Any = None) -> dict[str, Any]:
    home = Path.home()
    ext_files = _copy_dir_files(BUNDLED_EXTENSION_DIR, USER_EXTENSION_DIR)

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

    bridge_info = ensure_bridge_fn() if ensure_bridge_fn else None
    return {
        "ok": True,
        "extension_dir": str(USER_EXTENSION_DIR),
        "extension_files": ext_files,
        "skills": installed_skills,
        "rules": [],
        "bridge": bridge_info or {"ok": False},
    }
