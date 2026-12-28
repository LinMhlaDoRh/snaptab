"""Near-zero-token Windows desktop & installed application controller for snaptab.

Uses Windows UI Automation (UIA) accessibility trees instead of screenshots —
returning compact `[ref]` control snapshots + `--diff`, invoking native UIA
patterns (`Invoke`, `Value`, `Toggle`, `SelectionItem`), discovering installed
apps & direct CLIs, and optionally serving over localhost HTTP (`127.0.0.1:19227`)
so both interactive terminals and sandboxed AI agents can control authorized
Windows apps cleanly.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

from snaptab.config import DEFAULT_DESKTOP_PORT, STATE_DIR, validate_local_request
from snaptab.dom import collapse_repeated_items, compute_snap_diff

DESKTOP_REFS_PATH = STATE_DIR / "desktop_refs.json"
DESKTOP_SNAPS_PATH = STATE_DIR / "desktop_snaps.json"
UIA_WORKER_SRC_DIR = Path(__file__).resolve().parent / "uia_worker"
UIA_WORKER_BIN_DIR = STATE_DIR / "uia-worker"
UIA_WORKER_EXE = UIA_WORKER_BIN_DIR / "SnapTabUiaWorker.exe"


class PersistentUiaWorker:
    """Persistent .NET 10 Windows UIA worker eliminating ~1,450 ms PowerShell CLR cold starts."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self._build_attempted = False

    def _ensure_binary(self) -> Path | None:
        if os.name != "nt" or os.environ.get("SNAPTAB_UIA_WORKER", "").lower() == "ps":
            return None
        csproj = UIA_WORKER_SRC_DIR / "SnapTabUiaWorker.csproj"
        src_cs = UIA_WORKER_SRC_DIR / "Program.cs"
        needs_build = not UIA_WORKER_EXE.is_file()
        if not needs_build and src_cs.is_file():
            try:
                if src_cs.stat().st_mtime > UIA_WORKER_EXE.stat().st_mtime:
                    needs_build = True
            except OSError:
                pass
        if needs_build and not self._build_attempted:
            self._build_attempted = True
            dotnet = shutil.which("dotnet")
            if dotnet and csproj.is_file():
                UIA_WORKER_BIN_DIR.mkdir(parents=True, exist_ok=True)
                obj_dir = STATE_DIR / "uia-worker-obj"
                obj_dir.mkdir(parents=True, exist_ok=True)
                obj_prop = str(obj_dir) + os.sep
                try:
                    proc = subprocess.run(
                        [
                            dotnet,
                            "build",
                            str(csproj),
                            "-c",
                            "Release",
                            "-o",
                            str(UIA_WORKER_BIN_DIR),
                            f"-p:BaseIntermediateOutputPath={obj_prop}",
                            f"-p:MSBuildProjectExtensionsPath={obj_prop}",
                            "--nologo",
                        ],
                        capture_output=True,
                        text=True,
                        timeout=60,
                    )
                    if proc.returncode != 0:
                        return None
                except Exception:
                    return None
        return UIA_WORKER_EXE if UIA_WORKER_EXE.is_file() else None

    def _start_locked(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        exe = self._ensure_binary()
        if not exe:
            return False
        creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        try:
            self._proc = subprocess.Popen(
                [str(exe)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            assert self._proc.stdout is not None
            ready_line = self._proc.stdout.readline()
            if not ready_line:
                self.close()
                return False
            ready = json.loads(ready_line)
            return bool(ready.get("ready"))
        except Exception:
            self.close()
            return False

    def call(self, op: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Send one JSON-line request to the warm .NET UIA worker. Returns None if unavailable."""
        with self._lock:
            for attempt in range(2):
                if not self._start_locked():
                    return None
                assert self._proc is not None and self._proc.stdin is not None and self._proc.stdout is not None
                try:
                    req = json.dumps({"op": op, "params": params or {}}, ensure_ascii=False)
                    self._proc.stdin.write(req + "\n")
                    self._proc.stdin.flush()
                    line = self._proc.stdout.readline()
                    if not line:
                        self.close()
                        continue
                    return json.loads(line)
                except Exception:
                    self.close()
                    if attempt == 1:
                        return None
            return None

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin and proc.poll() is None:
                    proc.stdin.write('{"op":"quit"}\n')
                    proc.stdin.flush()
                    proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass

COMMON_CLI_TOOLS = [
    ("git", "Version control"),
    ("gh", "GitHub CLI"),
    ("code", "VS Code editor"),
    ("docker", "Docker containers"),
    ("ffmpeg", "Audio/video processing"),
    ("yt-dlp", "YouTube/media metadata & download"),
    ("soffice", "LibreOffice headless document conversion"),
    ("blender", "Blender 3D CLI"),
    ("vlc", "VLC media player"),
    ("winget", "Windows package manager"),
    ("python", "Python runtime"),
    ("uv", "Fast Python package & tool runner"),
    ("node", "Node.js runtime"),
    ("npm", "Node package manager"),
    ("curl", "HTTP client"),
    ("rg", "Ripgrep fast search"),
    ("fd", "Fast file finder"),
    ("obsidian", "Obsidian notes"),
]

_PS_UIA_PREAMBLE = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms
$stDllDir = Join-Path $env:USERPROFILE ".snaptab"
if (-not (Test-Path $stDllDir)) { New-Item -ItemType Directory -Path $stDllDir -Force | Out-Null }
$stDll = Join-Path $stDllDir "SnapTabWin32_v1.dll"
if (Test-Path $stDll) {
    Add-Type -Path $stDll
} else {
    $stSrc = @"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

public class SnapTabWinInfo {
    public long Hwnd;
    public int Pid;
    public string Proc;
    public string Title;
    public bool Hidden;
    public bool Elevated;
}

public class SnapTabWin32 {
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr hWnd, int nIndex);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern bool CloseHandle(IntPtr hObject);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int X, int Y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint dwFlags, uint dx, uint dy, uint dwData, UIntPtr dwExtraInfo);

    private static readonly HashSet<string> SkipClasses = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
        "IME", "MSCTFIME UI", "GDI+ Hook Window Class", "tooltips_class32", "ComboLBox",
        "DIEmWin", "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "DummyDWMListenerWindow", "EdgeUiInputTopWndClass",
        "ApplicationManager_ImmersiveShellWindow"
    };

    public static bool IsProcessElevatedBlocked(uint pid) {
        IntPtr h = OpenProcess(0x0400, false, pid); // PROCESS_QUERY_INFORMATION
        if (h == IntPtr.Zero) return true;
        CloseHandle(h);
        return false;
    }

    public static List<SnapTabWinInfo> FindWindows(bool includeHidden) {
        var visible = new List<SnapTabWinInfo>();
        var hidden = new List<SnapTabWinInfo>();
        var procNames = new Dictionary<int, string>();
        foreach (var p in Process.GetProcesses()) {
            try { procNames[p.Id] = p.ProcessName; } catch {}
        }
        var seenVisiblePids = new HashSet<int>();
        var seenKeys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        EnumWindows((h, l) => {
            uint pid;
            GetWindowThreadProcessId(h, out pid);
            if (pid == 0) return true;

            var titleSb = new StringBuilder(512);
            if (GetWindowText(h, titleSb, 512) <= 0) return true;
            string title = titleSb.ToString().Trim();
            if (string.IsNullOrEmpty(title)) return true;

            var clsSb = new StringBuilder(256);
            GetClassName(h, clsSb, 256);
            string cls = clsSb.ToString();
            if (SkipClasses.Contains(cls) || cls.StartsWith(".NET-BroadcastEventWindow", StringComparison.OrdinalIgnoreCase) || cls.Contains("tooltips_class32")) return true;
            if (title.Equals("Default IME", StringComparison.OrdinalIgnoreCase) || title.Equals("MSCTFIME UI", StringComparison.OrdinalIgnoreCase) || title.StartsWith("GDI+ Window", StringComparison.OrdinalIgnoreCase)) return true;

            bool vis = IsWindowVisible(h);
            int style = GetWindowLong(h, -16);   // GWL_STYLE
            int exStyle = GetWindowLong(h, -20); // GWL_EXSTYLE
            bool hasCaption = (style & 0x00C00000) == 0x00C00000;
            bool isTool = (exStyle & 0x00000080) != 0;
            if (!vis) {
                if (!includeHidden || !hasCaption || isTool) return true;
            }

            string proc = procNames.ContainsKey((int)pid) ? procNames[(int)pid] : ("pid-" + pid);
            string key = pid + "|" + title;
            if (!seenKeys.Add(key)) return true;

            var info = new SnapTabWinInfo {
                Hwnd = h.ToInt64(),
                Pid = (int)pid,
                Proc = proc,
                Title = title,
                Hidden = !vis,
                Elevated = IsProcessElevatedBlocked(pid)
            };
            if (vis) {
                seenVisiblePids.Add((int)pid);
                visible.Add(info);
            } else {
                hidden.Add(info);
            }
            return true;
        }, IntPtr.Zero);

        // Include hidden tray windows only for processes that do not already have a visible main window
        foreach (var hWin in hidden) {
            if (!seenVisiblePids.Contains(hWin.Pid)) {
                visible.Add(hWin);
            }
        }
        return visible;
    }

    public static SnapTabWinInfo MatchWindow(List<SnapTabWinInfo> wins, string query) {
        if (wins == null || wins.Count == 0) return null;
        string q = (query ?? "").Trim().ToLowerInvariant();
        if (string.IsNullOrEmpty(q)) return wins[0];
        string qNoExe = q.EndsWith(".exe") ? q.Substring(0, q.Length - 4) : q;
        // Tier 1: exact PID or exact process name
        foreach (var w in wins) {
            if (w.Pid.ToString() == q || w.Proc.ToLowerInvariant() == q || w.Proc.ToLowerInvariant() == qNoExe) return w;
        }
        // Tier 2: process name substring
        foreach (var w in wins) {
            if (w.Proc.ToLowerInvariant().Contains(qNoExe)) return w;
        }
        // Tier 3: window title substring
        foreach (var w in wins) {
            if (w.Title.ToLowerInvariant().Contains(q)) return w;
        }
        return null;
    }

    public static bool ForceForeground(IntPtr hWnd) {
        if (hWnd == IntPtr.Zero) return false;
        if (!IsWindowVisible(hWnd)) ShowWindow(hWnd, 5); // SW_SHOW (restores tray-hidden windows)
        if (IsIconic(hWnd)) ShowWindow(hWnd, 9);         // SW_RESTORE
        IntPtr fg = GetForegroundWindow();
        if (fg == hWnd) return true;
        uint fgPid;
        uint fgTid = fg != IntPtr.Zero ? GetWindowThreadProcessId(fg, out fgPid) : 0;
        uint curTid = GetCurrentThreadId();
        bool attached = false;
        if (fgTid != 0 && fgTid != curTid) {
            attached = AttachThreadInput(curTid, fgTid, true);
        }
        BringWindowToTop(hWnd);
        bool ok = SetForegroundWindow(hWnd);
        if (attached) AttachThreadInput(curTid, fgTid, false);
        return ok;
    }

    public static void ClickAt(int x, int y) {
        SetCursorPos(x, y);
        mouse_event(0x0002, 0, 0, 0, UIntPtr.Zero);
        mouse_event(0x0004, 0, 0, 0, UIntPtr.Zero);
    }
}
"@
    try {
        Add-Type -TypeDefinition $stSrc -OutputAssembly $stDll -OutputType Library
        Add-Type -Path $stDll
    } catch {
        Add-Type -TypeDefinition $stSrc
    }
}
"""


def _run_ps_json(script: str, timeout: float = 20.0) -> dict[str, Any]:
    if os.name != "nt":
        return {
            "ok": False,
            "error": "Native UIA desktop control is currently supported on Windows (os.name == 'nt').",
        }
    ps_exe = shutil.which("powershell") or shutil.which("pwsh") or "powershell.exe"
    full_script = _PS_UIA_PREAMBLE + "\n" + script
    import tempfile

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".ps1", encoding="utf-8-sig", delete=False
        ) as tf:
            tf.write(full_script)
            tmp_path = tf.name
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", tmp_path],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Desktop UIA command timed out after {timeout}s"}
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if out:
        # Take last valid JSON line/object
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            for line in reversed(out.splitlines()):
                s = line.strip()
                if s.startswith("{"):
                    try:
                        return json.loads(s)
                    except Exception:
                        continue
            return {"ok": False, "error": f"Non-JSON UIA output: {out[:400]}"}
    return {"ok": False, "error": err or f"PowerShell exited with code {proc.returncode}"}


def discover_installed_apps(match: str | None = None, limit: int = 40) -> dict[str, Any]:
    """Discover installed CLI tools and Windows Start Menu desktop apps."""
    needle = (match or "").strip().lower()
    clis: list[dict[str, str]] = []
    for name, desc in COMMON_CLI_TOOLS:
        path = shutil.which(name)
        if not path:
            continue
        if needle and needle not in name.lower() and needle not in desc.lower():
            continue
        clis.append({"name": name, "kind": "cli", "desc": desc, "path": path})

    apps: list[dict[str, str]] = []
    if os.name == "nt":
        start_dirs = [
            Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        ]
        seen: set[str] = set()
        for root in start_dirs:
            if not root.is_dir():
                continue
            for lnk in root.rglob("*.lnk"):
                stem = lnk.stem.strip()
                low = stem.lower()
                if not stem or low in seen or "uninstall" in low or "readme" in low or "help" in low:
                    continue
                if needle and needle not in low:
                    continue
                seen.add(low)
                apps.append({"name": stem, "kind": "app", "path": str(lnk)})
                if len(apps) >= limit:
                    break
            if len(apps) >= limit:
                break
        apps.sort(key=lambda x: x["name"].lower())

    return {
        "ok": True,
        "clis": clis[:limit],
        "apps": apps[:limit],
    }


def configure_autostart(remove: bool = False) -> dict[str, Any]:
    """Create or remove a Windows Startup shortcut for `snaptab app daemon`."""
    if os.name != "nt":
        return {"ok": False, "error": "Startup autostart is supported on Windows only."}
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return {"ok": False, "error": "APPDATA environment variable is not set."}
    startup_dir = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    shortcut_path = startup_dir / "SnapTabDesktop.lnk"
    if remove:
        if shortcut_path.is_file():
            shortcut_path.unlink()
            return {"ok": True, "removed": True, "path": str(shortcut_path)}
        return {"ok": True, "removed": False, "message": "Autostart shortcut was not installed."}

    snaptab_exe = shutil.which("snaptab") or sys.executable
    args = "app daemon" if Path(snaptab_exe).stem.lower() == "snaptab" else "-m snaptab.desktop"
    startup_dir.mkdir(parents=True, exist_ok=True)
    ps_script = (
        f"$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut({json.dumps(str(shortcut_path))}); "
        f"$sc.TargetPath = {json.dumps(str(snaptab_exe))}; "
        f"$sc.Arguments = {json.dumps(args)}; "
        f"$sc.WindowStyle = 7; "
        f"$sc.Description = 'SnapTab local Windows UIA desktop daemon (127.0.0.1:19227)'; "
        f"$sc.Save(); "
        f"[ordered]@{{ ok = $true; path = {json.dumps(str(shortcut_path))}; target = {json.dumps(str(snaptab_exe))} }} | ConvertTo-Json -Compress"
    )
    return _run_ps_json(ps_script, timeout=15.0)


def _save_refs(state: dict[str, Any]) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        DESKTOP_REFS_PATH.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _load_refs() -> dict[str, Any]:
    if not DESKTOP_REFS_PATH.is_file():
        return {}
    try:
        return json.loads(DESKTOP_REFS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_snaps(snaps: dict[str, dict[str, Any]]) -> None:
    try:
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        # Keep only the 20 most recent windows to avoid unbounded growth
        if len(snaps) > 20:
            keys = list(snaps.keys())[-20:]
            snaps = {k: snaps[k] for k in keys}
        DESKTOP_SNAPS_PATH.write_text(json.dumps(snaps, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _load_snaps() -> dict[str, dict[str, Any]]:
    if not DESKTOP_SNAPS_PATH.is_file():
        return {}
    try:
        data = json.loads(DESKTOP_SNAPS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _to_sendkeys(keys: str) -> str:
    """Convert human-readable shortcuts like 'Ctrl+S', 'Alt+F4', 'Enter' to SendKeys syntax."""
    mapping = {
        "enter": "{ENTER}",
        "return": "{ENTER}",
        "esc": "{ESC}",
        "escape": "{ESC}",
        "tab": "{TAB}",
        "backspace": "{BACKSPACE}",
        "delete": "{DELETE}",
        "del": "{DELETE}",
        "up": "{UP}",
        "down": "{DOWN}",
        "left": "{LEFT}",
        "right": "{RIGHT}",
        "home": "{HOME}",
        "end": "{END}",
        "pgup": "{PGUP}",
        "pgdn": "{PGDN}",
        "space": " ",
        "f1": "{F1}", "f2": "{F2}", "f3": "{F3}", "f4": "{F4}",
        "f5": "{F5}", "f6": "{F6}", "f7": "{F7}", "f8": "{F8}",
        "f9": "{F9}", "f10": "{F10}", "f11": "{F11}", "f12": "{F12}",
    }
    raw = keys.strip()
    if "+" not in raw:
        return mapping.get(raw.lower(), raw)
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    prefix = ""
    for mod in parts[:-1]:
        ml = mod.lower()
        if ml in ("ctrl", "control"):
            prefix += "^"
        elif ml == "alt":
            prefix += "%"
        elif ml == "shift":
            prefix += "+"
    key = parts[-1]
    key_out = mapping.get(key.lower(), key.lower() if len(key) == 1 else key)
    return f"{prefix}({key_out})" if len(key_out) == 1 and prefix else f"{prefix}{key_out}"


class PlatformAdapter:
    """Normalized cross-platform desktop accessibility adapter trait (Windows UIA / macOS AX / Linux AT-SPI2)."""

    platform_name: str = "unknown"

    def check_permissions(self) -> dict[str, Any]:
        return {"ok": True, "platform": self.platform_name}

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def close(self) -> None:
        pass


class MacOsAxAdapter(PlatformAdapter):
    """macOS AXUIElement adapter with explicit TCC Accessibility probe (prevents silent CGEventPost drops)."""

    platform_name = "darwin"

    def check_permissions(self) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                ["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true'],
                capture_output=True,
                text=True,
                timeout=3.0,
            )
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "code": "accessibility_permission_denied",
                    "platform": "darwin",
                    "error": "macOS TCC Accessibility permission denied. Grant Accessibility access in System Settings > Privacy & Security > Accessibility.",
                }
            return {"ok": True, "platform": "darwin", "frontmost": proc.stdout.strip()}
        except Exception as exc:
            return {"ok": False, "code": "accessibility_permission_denied", "platform": "darwin", "error": str(exc)}

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "ping":
            return {"ok": True, "desktop": True, "platform": "darwin"}
        perm = self.check_permissions()
        if not perm.get("ok"):
            return perm
        return {"ok": False, "platform": "darwin", "error": f"macOS AX op '{op}' requires macOS host runtime."}


class LinuxAtSpiAdapter(PlatformAdapter):
    """Linux AT-SPI2 / Wayland RemoteDesktop portal adapter."""

    platform_name = "linux"

    def check_permissions(self) -> dict[str, Any]:
        has_dbus = bool(os.environ.get("DBUS_SESSION_BUS_ADDRESS"))
        if not has_dbus:
            return {
                "ok": False,
                "code": "atspi_bus_unavailable",
                "platform": "linux",
                "error": "Linux D-Bus session bus (org.a11y.atspi) is not available.",
            }
        return {"ok": True, "platform": "linux", "wayland": bool(os.environ.get("WAYLAND_DISPLAY"))}

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "ping":
            return {"ok": True, "desktop": True, "platform": "linux"}
        perm = self.check_permissions()
        if not perm.get("ok"):
            return perm
        return {"ok": False, "platform": "linux", "error": f"Linux AT-SPI2 op '{op}' requires Linux desktop session."}


def get_platform_adapter() -> PlatformAdapter:
    if os.name == "nt":
        return DesktopController()
    if sys.platform == "darwin":
        return MacOsAxAdapter()
    return LinuxAtSpiAdapter()


class DesktopController(PlatformAdapter):
    """Stateful Windows UIA desktop controller with `[ref]` caching and `--diff`."""

    platform_name = "nt"

    def __init__(self) -> None:
        self._last_snaps: dict[str, dict[str, Any]] = _load_snaps()
        self._refs: dict[str, Any] = _load_refs()
        self._worker = PersistentUiaWorker()

    def close(self) -> None:
        self._worker.close()

    def execute(self, op: str, params: dict[str, Any]) -> dict[str, Any]:
        if op == "ping":
            return {"ok": True, "desktop": True, "platform": os.name}

        if op == "clipboard_secret":
            res = self._worker.call("clipboard_secret", {"text": str(params.get("text") or "")})
            if res is not None:
                return res
            return {"ok": False, "error": "Persistent .NET UIA worker unavailable for privacy-flagged clipboard write"}

        if op == "installed":
            return discover_installed_apps(
                match=params.get("match"),
                limit=int(params.get("limit", 40)),
            )

        if op == "windows":
            w_res = self._worker.call("windows", {"include_hidden": True})
            if w_res is not None and w_res.get("ok"):
                wins = w_res.get("windows") or []
                return {"ok": True, "count": len(wins), "windows": wins, "worker": "dotnet-uia"}
            script = r"""
$wins = [SnapTabWin32]::FindWindows($true)
$list = @()
$idx = 0
foreach ($w in $wins) {
    $entry = [ordered]@{
        index = $idx
        pid = $w.Pid
        proc = $w.Proc
        title = $w.Title
        hwnd = $w.Hwnd
    }
    if ($w.Hidden) { $entry["hidden"] = $true }
    if ($w.Elevated) { $entry["elevated"] = $true }
    $list += $entry
    $idx++
}
[ordered]@{ ok = $true; count = $list.Count; windows = $list } | ConvertTo-Json -Depth 4 -Compress
"""
            return _run_ps_json(script)

        if op == "foreground_check":
            res = self._worker.call(
                "foreground_check",
                {
                    "snap_if_dialog": bool(params.get("snap_if_dialog", True)),
                    "limit": int(params.get("limit", 30)),
                    "since_ms": int(params.get("since_ms", 0)),
                },
            )
            if res is not None:
                if res.get("is_dialog") and isinstance(res.get("dialog_snap"), dict):
                    res["handoff"] = "UIA_DIALOG"
                return res
            return {"ok": False, "error": "Persistent .NET UIA worker unavailable for foreground_check"}

        if op == "focus":
            query = str(params.get("window") or "").strip()
            if not query:
                return {"ok": False, "error": "Missing window name/PID to focus"}
            w_res = self._worker.call("focus", {"window": query})
            if w_res is not None:
                return w_res
            script = f"""
$q = {json.dumps(query)}.ToLower()
$wins = [SnapTabWin32]::FindWindows($true)
$hit = [SnapTabWin32]::MatchWindow($wins, $q)
if (-not $hit) {{
    [ordered]@{{ ok = $false; error = "No open or tray window matching '{query}'" }} | ConvertTo-Json -Compress
}} elseif ($hit.Elevated) {{
    [ordered]@{{ ok = $false; error = "Target '$($hit.Proc)' (pid=$($hit.Pid)) is running elevated as Administrator (Windows UIPI blocks non-elevated control). Run 'snaptab app daemon --elevated' (approves UAC once) or run '$($hit.Proc)' without Administrator privileges." }} | ConvertTo-Json -Compress
}} else {{
    $hwnd = [IntPtr]$hit.Hwnd
    [SnapTabWin32]::ForceForeground($hwnd) | Out-Null
    [ordered]@{{ ok = $true; pid = $hit.Pid; proc = $hit.Proc; title = $hit.Title; restored_from_tray = $hit.Hidden }} | ConvertTo-Json -Compress
}}
"""
            return _run_ps_json(script)

        if op == "launch":
            target = str(params.get("target") or "").strip()
            if not target:
                return {"ok": False, "error": "Missing app name or executable to launch"}
            if os.name != "nt":
                return {"ok": False, "error": "App launch is supported on Windows"}
            # Resolve Start Menu shortcut if not directly on PATH or known UWP alias
            exe_path = shutil.which(target)
            if not exe_path and not Path(target).exists() and target.lower() not in ("calc", "calculator", "settings") and "!" not in target:
                disc = discover_installed_apps(match=target, limit=5)
                if disc.get("apps"):
                    exe_path = disc["apps"][0]["path"]
            launch_target = exe_path or target
            w_res = self._worker.call("launch", {"target": launch_target})
            if w_res is not None and w_res.get("ok"):
                return w_res
            try:
                os.startfile(launch_target)  # type: ignore[attr-defined]
                return {"ok": True, "launched": launch_target}
            except Exception as exc:
                return {"ok": False, "error": f"Could not launch '{target}': {exc}"}

        if op == "close":
            query = str(params.get("window") or "").strip()
            if not query:
                return {"ok": False, "error": "Missing window name/PID to close"}
            w_res = self._worker.call("close", {"window": query})
            if w_res is not None:
                return w_res
            script = f"""
$q = {json.dumps(query)}.ToLower()
$procs = Get-Process | Where-Object {{ $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle }}
$hit = $null
foreach ($p in $procs) {{
    if ($p.Id.ToString() -eq $q -or $p.ProcessName.ToLower().Contains($q) -or $p.MainWindowTitle.ToLower().Contains($q)) {{
        $hit = $p; break
    }}
}}
if (-not $hit) {{
    [ordered]@{{ ok = $false; error = "No open window matching '{query}'" }} | ConvertTo-Json -Compress
}} else {{
    $closed = $hit.CloseMainWindow()
    [ordered]@{{ ok = $true; closed = $closed; pid = $hit.Id; title = $hit.MainWindowTitle }} | ConvertTo-Json -Compress
}}
"""
            return _run_ps_json(script)

        if op == "snap":
            return self._snap(params)

        if op in ("click", "fill"):
            res = self._interact(op, params)
            if res.get("ok") and (params.get("diff") or params.get("snap")):
                snap_res = self._snap({
                    "window": params.get("window") or res.get("window_title"),
                    "limit": int(params.get("limit", 50)),
                    "diff": bool(params.get("diff")),
                })
                if snap_res.get("ok"):
                    res["snap"] = snap_res
            return res

        if op == "keys":
            keys = str(params.get("keys") or "")
            if not keys:
                return {"ok": False, "error": "Missing keys to send"}
            win_q = str(params.get("window") or "")
            w_res = self._worker.call("keys", {"keys": keys, "window": win_q})
            if w_res is not None:
                return w_res
            sk = _to_sendkeys(keys)
            script = f"""
$q = {json.dumps(win_q)}.ToLower()
if ($q) {{
    $wins = [SnapTabWin32]::FindWindows($true)
    $w = [SnapTabWin32]::MatchWindow($wins, $q)
    if ($w) {{
        if ($w.Elevated) {{
            [ordered]@{{ ok = $false; error = "Target '$($w.Proc)' is elevated as Administrator (Windows UIPI blocks non-elevated keys). Run 'snaptab app daemon --elevated' to approve UAC once." }} | ConvertTo-Json -Compress
            exit 0
        }}
        [SnapTabWin32]::ForceForeground([IntPtr]$w.Hwnd) | Out-Null
        Start-Sleep -Milliseconds 120
    }}
}}
[System.Windows.Forms.SendKeys]::SendWait({json.dumps(sk)})
[ordered]@{{ ok = $true; sent = {json.dumps(keys)} }} | ConvertTo-Json -Compress
"""
            return _run_ps_json(script)

        return {"ok": False, "error": f"Unknown desktop operation: {op}"}

    def _snap(self, params: dict[str, Any]) -> dict[str, Any]:
        window_q = str(params.get("window") or "").strip()
        limit = int(params.get("limit", 50))
        only = str(params.get("only") or "").strip().lower()
        match_q = str(params.get("match") or "").strip().lower()
        want_diff = bool(params.get("diff"))

        res = self._worker.call(
            "snap",
            {"window": window_q, "limit": limit, "only": only, "match": match_q},
        )
        if res is None:
            script = rf"""
$q = {json.dumps(window_q)}.ToLower()
$limit = {limit}
$only = {json.dumps(only)}
$matchQ = {json.dumps(match_q)}
$targetEl = $null
$winTitle = ""
$winPid = 0
$winProc = ""
if ($q) {{
    $wins = [SnapTabWin32]::FindWindows($true)
    $hitWin = [SnapTabWin32]::MatchWindow($wins, $q)
    if (-not $hitWin) {{
        [ordered]@{{ ok = $false; error = "No open or tray window matching '{window_q}'" }} | ConvertTo-Json -Compress
        exit 0
    }}
    if ($hitWin.Elevated) {{
        [ordered]@{{ ok = $false; error = "Target '$($hitWin.Proc)' (pid=$($hitWin.Pid)) is running elevated as Administrator (Windows UIPI blocks non-elevated UIA). Run 'snaptab app daemon --elevated' (approves UAC once) or run '$($hitWin.Proc)' without Administrator privileges." }} | ConvertTo-Json -Compress
        exit 0
    }}
    $hwnd = [IntPtr]$hitWin.Hwnd
    if ($hitWin.Hidden) {{
        [SnapTabWin32]::ForceForeground($hwnd) | Out-Null
        Start-Sleep -Milliseconds 200
    }}
    $targetEl = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $winTitle = $hitWin.Title
    $winPid = $hitWin.Pid
    $winProc = $hitWin.Proc
}} else {{
    $focused = [System.Windows.Automation.AutomationElement]::FocusedElement
    if ($focused) {{
        $winPid = $focused.Current.ProcessId
        try {{
            $p = Get-Process -Id $winPid -ErrorAction SilentlyContinue
            if ($p -and $p.MainWindowHandle -ne 0) {{
                $targetEl = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
                $winTitle = $p.MainWindowTitle
                $winProc = $p.ProcessName
            }}
        }} catch {{}}
    }}
    if (-not $targetEl) {{
        $procs = @(Get-Process | Where-Object {{ $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle }})
        if ($procs.Count -eq 0) {{
            [ordered]@{{ ok = $false; error = "No visible desktop windows found (if running in a sandbox, start `snaptab app daemon` in your Windows terminal)." }} | ConvertTo-Json -Compress
            exit 0
        }}
        $p = $procs[0]
        $targetEl = [System.Windows.Automation.AutomationElement]::FromHandle($p.MainWindowHandle)
        $winTitle = $p.MainWindowTitle
        $winPid = $p.Id
        $winProc = $p.ProcessName
    }}
}}

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$shortMap = @{{
    Button="btn"; Edit="edit"; ComboBox="sel"; CheckBox="chk"; RadioButton="radio";
    MenuItem="menu"; TabItem="tab"; ListItem="item"; Hyperlink="link"; TreeItem="tree";
    Document="doc"; Slider="slider"
}}
$ctConds = @(
    [System.Windows.Automation.ControlType]::Button,
    [System.Windows.Automation.ControlType]::Edit,
    [System.Windows.Automation.ControlType]::ComboBox,
    [System.Windows.Automation.ControlType]::CheckBox,
    [System.Windows.Automation.ControlType]::RadioButton,
    [System.Windows.Automation.ControlType]::MenuItem,
    [System.Windows.Automation.ControlType]::TabItem,
    [System.Windows.Automation.ControlType]::ListItem,
    [System.Windows.Automation.ControlType]::Hyperlink,
    [System.Windows.Automation.ControlType]::TreeItem,
    [System.Windows.Automation.ControlType]::Document,
    [System.Windows.Automation.ControlType]::Slider
) | ForEach-Object {{ New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $_) }}
$orCond = New-Object System.Windows.Automation.OrCondition($ctConds)
$visCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
$findCond = New-Object System.Windows.Automation.AndCondition($orCond, $visCond)

$cr = New-Object System.Windows.Automation.CacheRequest
$cr.TreeScope = [System.Windows.Automation.TreeScope]::Element
$cr.AutomationElementMode = [System.Windows.Automation.AutomationElementMode]::None
$cr.Add([System.Windows.Automation.AutomationElement]::ControlTypeProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::NameProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::AutomationIdProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::BoundingRectangleProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::IsEnabledProperty)
$cr.Add([System.Windows.Automation.ValuePattern]::Pattern)
$cr.Add([System.Windows.Automation.ValuePattern]::ValueProperty)

$scope = $cr.Activate()
try {{
    $all = $targetEl.FindAll([System.Windows.Automation.TreeScope]::Descendants, $findCond)
}} finally {{
    $scope.Dispose()
}}
$items = @()
$total = 0
$ref = 0
$count = $all.Count
for ($i = 0; $i -lt $count; $i++) {{
    $el = $all.Item($i)
    try {{
        $ct = $el.Cached.ControlType.ProgrammaticName -replace '^ControlType\.', ''
        $tag = $shortMap[$ct]
        if (-not $tag) {{ continue }}
        $total++
        if ($items.Count -ge $limit) {{ continue }}
        if ($only -eq "buttons" -and $tag -notin @("btn","menu","tab")) {{ continue }}
        if ($only -eq "inputs" -and $tag -notin @("edit","sel","chk","radio","doc")) {{ continue }}
        if ($only -eq "menus" -and $tag -ne "menu") {{ continue }}
        $name = ($el.Cached.Name -replace '\s+', ' ').Trim()
        $aid = ($el.Cached.AutomationId -replace '\s+', ' ').Trim()
        $val = ""
        $vp = $null
        if ($el.TryGetCachedPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
            try {{ $val = ($vp.Cached.Value -replace '\s+', ' ').Trim() }} catch {{}}
        }}
        if (-not $name -and -not $aid -and $tag -notin @("edit","doc","sel")) {{ continue }}
        if ($matchQ) {{
            $hay = "$name $aid $val $tag".ToLower()
            if (-not $hay.Contains($matchQ)) {{ continue }}
        }}
        $rect = $el.Cached.BoundingRectangle
        if ($rect.Width -lt 2 -or $rect.Height -lt 2) {{ continue }}
        $ref++
        $cx = [int]($rect.Left + $rect.Width / 2)
        $cy = [int]($rect.Top + $rect.Height / 2)
        $item = [ordered]@{{
            ref = $ref
            tag = $tag
            control_type = $ct
            label = if ($name.Length -gt 60) {{ $name.Substring(0, 59) + "…" }} else {{ $name }}
            automation_id = $aid
            cx = $cx
            cy = $cy
        }}
        if ($val) {{
            $item["value"] = if ($val.Length -gt 40) {{ $val.Substring(0, 39) + "…" }} else {{ $val }}
        }}
        if (-not $el.Cached.IsEnabled) {{ $item["disabled"] = $true }}
        $items += $item
    }} catch {{ continue }}
}}
$sw.Stop()

[ordered]@{{
    ok = $true
    title = $winTitle
    url = "app://$winProc (pid=$winPid)"
    pid = $winPid
    proc = $winProc
    uia_ms = [math]::Round($sw.Elapsed.TotalMilliseconds, 1)
    total_found = $total
    shown = $items.Count
    items = $items
}} | ConvertTo-Json -Depth 5 -Compress
"""
            res = _run_ps_json(script, timeout=25.0)
        if not res.get("ok"):
            return res

        if not params.get("all") and isinstance(res.get("items"), list):
            res["items"] = collapse_repeated_items(res["items"])
            res["shown"] = len(res["items"])

        win_key = f"{res.get('proc', '')}:{res.get('pid', '')}"
        prev = self._last_snaps.get(win_key)
        self._last_snaps[win_key] = res
        _save_snaps(self._last_snaps)
        self._refs = {
            "pid": res.get("pid"),
            "proc": res.get("proc"),
            "title": res.get("title"),
            "items": res.get("items", []),
        }
        _save_refs(self._refs)

        if want_diff:
            return compute_snap_diff(prev, res)
        return res

    def _interact(self, action: str, params: dict[str, Any]) -> dict[str, Any]:
        target = str(params.get("target") or "").strip()
        if target.startswith("@"):
            target = target[1:]
        win_q = str(params.get("window") or "").strip()
        text = str(params.get("text") or "")
        submit = bool(params.get("submit"))

        ref_item: dict[str, Any] | None = None
        if target.isdigit():
            ref_num = int(target)
            for it in self._refs.get("items") or []:
                if it.get("ref") == ref_num:
                    ref_item = it
                    break
            if not ref_item:
                return {"ok": False, "error": f"Desktop @ref {ref_num} not found. Run `snaptab app snap` first."}
            if not win_q and self._refs.get("pid"):
                win_q = str(self._refs["pid"])

        want_name = (ref_item.get("label") or "") if ref_item else target
        want_aid = (ref_item.get("automation_id") or "") if ref_item else ""
        want_ct = (ref_item.get("control_type") or "") if ref_item else ""
        cx = int(ref_item.get("cx", 0)) if ref_item else 0
        cy = int(ref_item.get("cy", 0)) if ref_item else 0

        w_res = self._worker.call(
            "interact",
            {
                "action": action,
                "window": win_q,
                "want_name": want_name,
                "want_aid": want_aid,
                "want_ct": want_ct,
                "cx": cx,
                "cy": cy,
                "text": text,
                "submit": submit,
            },
        )
        if w_res is not None:
            return w_res

        script = rf"""
$q = {json.dumps(win_q)}.ToLower()
$action = {json.dumps(action)}
$wantName = {json.dumps(want_name)}
$wantAid = {json.dumps(want_aid)}
$wantCt = {json.dumps(want_ct)}
$cx = {cx}
$cy = {cy}
$fillText = {json.dumps(text)}
$submit = ${str(submit).lower()}

$targetWin = $null
$winTitle = ""
$wins = [SnapTabWin32]::FindWindows($true)
$w = [SnapTabWin32]::MatchWindow($wins, $q)
if ($w) {{
    if ($w.Elevated) {{
        [ordered]@{{ ok = $false; error = "Target '$($w.Proc)' (pid=$($w.Pid)) is running elevated as Administrator (Windows UIPI blocks non-elevated UIA). Run 'snaptab app daemon --elevated' (approves UAC once) or run '$($w.Proc)' without Administrator privileges." }} | ConvertTo-Json -Compress
        exit 0
    }}
    $hwnd = [IntPtr]$w.Hwnd
    [SnapTabWin32]::ForceForeground($hwnd) | Out-Null
    if ($w.Hidden) {{ Start-Sleep -Milliseconds 200 }}
    $targetWin = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $winTitle = $w.Title
}}
if (-not $targetWin) {{
    [ordered]@{{ ok = $false; error = "Target window not found" }} | ConvertTo-Json -Compress
    exit 0
}}

$hit = $null
$cr = New-Object System.Windows.Automation.CacheRequest
$cr.TreeScope = [System.Windows.Automation.TreeScope]::Element
$cr.AutomationElementMode = [System.Windows.Automation.AutomationElementMode]::Full
$cr.Add([System.Windows.Automation.AutomationElement]::AutomationIdProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::NameProperty)
$cr.Add([System.Windows.Automation.AutomationElement]::ControlTypeProperty)
$visCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::IsOffscreenProperty, $false)
$scope = $cr.Activate()
try {{
    if ($wantAid) {{
        $aidCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $wantAid)
        $aidAll = $targetWin.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.AndCondition($aidCond, $visCond)))
        for ($i = 0; $i -lt $aidAll.Count; $i++) {{
            $el = $aidAll.Item($i)
            try {{
                if (-not $wantCt -or ($el.Cached.ControlType.ProgrammaticName -replace '^ControlType\.', '') -eq $wantCt) {{
                    $hit = $el; break
                }}
            }} catch {{ continue }}
        }}
    }}
    if (-not $hit -and $wantName) {{
        $all = $targetWin.FindAll([System.Windows.Automation.TreeScope]::Descendants, $visCond)
        for ($i = 0; $i -lt $all.Count; $i++) {{
            $el = $all.Item($i)
            try {{
                $nm = ($el.Cached.Name -replace '\s+', ' ').Trim()
                if ($nm -eq $wantName -or ($nm.ToLower().Contains($wantName.ToLower()) -and -not $wantAid)) {{
                    if (-not $wantCt -or ($el.Cached.ControlType.ProgrammaticName -replace '^ControlType\.', '') -eq $wantCt) {{
                        $hit = $el; break
                    }}
                }}
            }} catch {{ continue }}
        }}
    }}
}} finally {{
    $scope.Dispose()
}}

if ($action -eq "click") {{
    if ($hit) {{
        $ip = $null
        $tp = $null
        $sp = $null
        if ($hit.TryGetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern, [ref]$ip)) {{
            $ip.Invoke()
            [ordered]@{{ ok = $true; method = "uia-invoke"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
            exit 0
        }}
        if ($hit.TryGetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern, [ref]$tp)) {{
            $tp.Toggle()
            [ordered]@{{ ok = $true; method = "uia-toggle"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
            exit 0
        }}
        if ($hit.TryGetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern, [ref]$sp)) {{
            $sp.Select()
            [ordered]@{{ ok = $true; method = "uia-select"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
            exit 0
        }}
        $r = $hit.Current.BoundingRectangle
        [SnapTabWin32]::ClickAt([int]($r.Left + $r.Width / 2), [int]($r.Top + $r.Height / 2))
        [ordered]@{{ ok = $true; method = "rect-click"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
        exit 0
    }}
    if ($cx -gt 0 -and $cy -gt 0) {{
        [SnapTabWin32]::ClickAt($cx, $cy)
        [ordered]@{{ ok = $true; method = "cached-rect-click"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
        exit 0
    }}
    [ordered]@{{ ok = $false; error = "Control not found: $wantName" }} | ConvertTo-Json -Compress
    exit 0
}}

if ($action -eq "fill") {{
    if (-not $hit) {{
        [ordered]@{{ ok = $false; error = "Input control not found: $wantName" }} | ConvertTo-Json -Compress
        exit 0
    }}
    $vp = $null
    if ($hit.TryGetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern, [ref]$vp)) {{
        $vp.SetValue($fillText)
        if ($submit) {{
            $hit.SetFocus()
            [System.Windows.Forms.SendKeys]::SendWait("{{ENTER}}")
        }}
        [ordered]@{{ ok = $true; method = "uia-value"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
        exit 0
    }}
    $hit.SetFocus()
    Start-Sleep -Milliseconds 80
    [System.Windows.Forms.SendKeys]::SendWait("^a")
    [System.Windows.Forms.SendKeys]::SendWait($fillText)
    if ($submit) {{ [System.Windows.Forms.SendKeys]::SendWait("{{ENTER}}") }}
    [ordered]@{{ ok = $true; method = "focus-sendkeys"; window_title = $winTitle; target = $wantName }} | ConvertTo-Json -Compress
    exit 0
}}
"""
        return _run_ps_json(script, timeout=20.0)


def format_desktop_compact(op: str, res: dict[str, Any]) -> str:
    """Format a DesktopController result into ultra-compact plain text for CLI & native shim."""
    if not res.get("ok"):
        return f"ERROR: {res.get('error', 'unknown error')}\n"
    if op == "windows":
        wins = res.get("windows") or []
        lines = [f"WINDOWS {len(wins)}"]
        for w in wins:
            flags = []
            if w.get("hidden"):
                flags.append("tray")
            if w.get("elevated"):
                flags.append("elevated")
            tag = f" [{' '.join(flags)}]" if flags else ""
            title = str(w.get("title", "")).replace("\n", " ").strip()
            if len(title) > 60:
                title = title[:59] + "…"
            lines.append(f"[{w['index']}] {title} | proc={w.get('proc')} pid={w.get('pid')}{tag}")
        return "\n".join(lines) + "\n"
    if op == "installed":
        clis = res.get("clis") or []
        apps = res.get("apps") or []
        lines = [f"INSTALLED clis={len(clis)} apps={len(apps)}"]
        for c in clis:
            lines.append(f"[cli] {c['name']} — {c.get('desc', '')}")
        for a in apps:
            lines.append(f"[app] {a['name']}")
        return "\n".join(lines) + "\n"
    if op == "foreground_check":
        if res.get("is_dialog") and isinstance(res.get("dialog_snap"), dict):
            ds = res["dialog_snap"]
            lines = [f"[HANDOFF: UIA_DIALOG] {res.get('title', '')} | class={res.get('class_name', '')} proc={res.get('proc', '')} pid={res.get('pid', 0)}"]
            for it in ds.get("items") or []:
                lbl = f' "{it.get("label", "")}"' if it.get("label") else ""
                lines.append(f"@{it.get('ref')} {it.get('tag')}{lbl}")
            return "\n".join(lines) + "\n"
        return f"FOREGROUND proc={res.get('proc', '')} pid={res.get('pid', 0)} class={res.get('class_name', '')} dialog={res.get('is_dialog', False)} title={res.get('title', '')}\n"
    if op == "snap" or "snap" in res:
        target = res["snap"] if "snap" in res else res
        lines = [f"{target.get('title', '')} | {target.get('url', '')}"]
        if target.get("diff"):
            if target.get("unchanged"):
                lines.append("UNCHANGED")
            else:
                for it in target.get("items") or []:
                    lbl = f' "{it.get("label", "")}"' if it.get("label") else ""
                    val = f'={it.get("value")}' if it.get("value") else ""
                    lines.append(f"+@{it.get('ref')} {it.get('tag')}{lbl}{val}")
                for rm in target.get("removed") or []:
                    lines.append(f"-{rm}")
        else:
            for it in target.get("items") or []:
                lbl = f' "{it.get("label", "")}"' if it.get("label") else ""
                val = f'={it.get("value")}' if it.get("value") else ""
                lines.append(f"@{it.get('ref')} {it.get('tag')}{lbl}{val}")
        return "\n".join(lines) + "\n"
    summary = {k: v for k, v in res.items() if k != "ok"}
    return "OK" + (f" {json.dumps(summary, ensure_ascii=False)}" if summary else "") + "\n"


def run_desktop_daemon(port: int = DEFAULT_DESKTOP_PORT) -> None:
    """Serve DesktopController over 127.0.0.1 HTTP for fast, sandbox-safe access."""
    controller = DesktopController()
    should_stop = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            nonlocal should_stop
            ok_auth, status_code, err_msg = validate_local_request(dict(self.headers.items()))
            if not ok_auth:
                out = json.dumps({"ok": False, "error": err_msg}).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("X-SnapTab-Ok", "0")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            accept = (self.headers.get("Accept") or "").lower()
            try:
                payload = json.loads(raw)
                op = payload.get("op", "")
                params = payload.get("params", {})
                if op == "stop":
                    should_stop = True
                    res: dict[str, Any] = {"ok": True, "message": "desktop daemon stopping"}
                else:
                    res = controller.execute(op, params)
                is_ok = "1" if res.get("ok") else "0"
                if "text/plain" in accept:
                    out = format_desktop_compact(op, res).encode("utf-8")
                    ctype = "text/plain; charset=utf-8"
                else:
                    out = json.dumps(res, ensure_ascii=False).encode("utf-8")
                    ctype = "application/json; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("X-SnapTab-Ok", is_ok)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            except Exception as exc:
                out = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-SnapTab-Ok", "0")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 0.5
    try:
        while not should_stop:
            server.handle_request()
    finally:
        server.server_close()
        controller.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="snaptab Windows UIA desktop daemon")
    parser.add_argument("--port", type=int, default=DEFAULT_DESKTOP_PORT)
    args = parser.parse_args()
    run_desktop_daemon(port=args.port)


if __name__ == "__main__":
    main()
