"""Builder and locator for the compiled Win32 C CLI shim (snaptab-shim.exe)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from snaptab.config import STATE_DIR

SHIM_SRC = Path(__file__).resolve().parent / "snaptab_shim.c"
SHIM_EXE = STATE_DIR / "snaptab-shim.exe"


def _find_vcvars64() -> Path | None:
    if os.name != "nt":
        return None
    candidates = [
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"),
        Path(r"C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"),
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def build_cli_shim(force: bool = False) -> Path | None:
    """Compile snaptab_shim.c into ~/.snaptab/snaptab-shim.exe using MSVC cl.exe."""
    if os.name != "nt" or not SHIM_SRC.is_file():
        return None
    if not force and SHIM_EXE.is_file() and SHIM_EXE.stat().st_mtime >= SHIM_SRC.stat().st_mtime:
        return SHIM_EXE
    vcvars = _find_vcvars64()
    if not vcvars:
        return None
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    obj_path = STATE_DIR / "snaptab_shim.obj"
    cmd = (
        f'call "{vcvars}" >nul && '
        f'cl /nologo /O2 /W3 /Fe:"{SHIM_EXE}" /Fo:"{obj_path}" "{SHIM_SRC}" winhttp.lib'
    )
    proc = subprocess.run(
        cmd,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    try:
        obj_path.unlink(missing_ok=True)
    except OSError:
        pass
    if proc.returncode == 0 and SHIM_EXE.is_file():
        return SHIM_EXE
    return None


def get_cli_shim_path() -> Path | None:
    if SHIM_EXE.is_file():
        return SHIM_EXE
    return build_cli_shim(force=False)
