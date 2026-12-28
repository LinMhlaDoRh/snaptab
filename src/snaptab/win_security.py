"""Windows NTFS Protected DACL, Job Object breakaway, and child process containment.

On POSIX platforms, falls back cleanly to 0o600 permissions and start_new_session=True.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Any

# Win32 Process Creation Flags
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_BREAKAWAY_FROM_JOB = 0x01000000
CREATE_NO_WINDOW = 0x08000000

# Win32 Security Constants
SE_FILE_OBJECT = 1
DACL_SECURITY_INFORMATION = 0x00000004
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
SDDL_REVISION_1 = 1
TOKEN_QUERY = 0x0008
TokenUser = 1

# Win32 Job Object Constants
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


def get_current_user_sid() -> str | None:
    """Return the current Windows user SID string (e.g. 'S-1-5-21-...') via Win32 API."""
    if os.name != "nt":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        advapi32 = ctypes.windll.advapi32

        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
        advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        h_token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(h_token)):
            return None
        try:
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(h_token, TokenUser, None, 0, ctypes.byref(needed))
            if needed.value == 0:
                return None
            buf = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(h_token, TokenUser, buf, needed.value, ctypes.byref(needed)):
                return None
            # TOKEN_USER starts with SID_AND_ATTRIBUTES { PSID Sid; DWORD Attributes; }
            sid_ptr = ctypes.c_void_p.from_buffer_copy(buf.raw[: ctypes.sizeof(ctypes.c_void_p)])
            str_sid = wintypes.LPWSTR()
            if not advapi32.ConvertSidToStringSidW(sid_ptr, ctypes.byref(str_sid)):
                return None
            try:
                return str(str_sid.value)
            finally:
                kernel32.LocalFree(str_sid)
        finally:
            kernel32.CloseHandle(h_token)
    except Exception:
        return None


def harden_file_dacl(path: Path) -> bool:
    """Apply fail-closed owner-only permissions (SE_DACL_PROTECTED on Windows, 0o600 on POSIX)."""
    p = Path(path)
    if os.name != "nt":
        try:
            os.chmod(p, 0o600)
            return True
        except OSError:
            return False

    user_sid = get_current_user_sid()
    if not user_sid:
        return False

    # Protected DACL (D:P): strips inherited ACEs, grants Full Access only to current user SID & SYSTEM
    sddl = f"D:P(A;;FA;;;{user_sid})(A;;FA;;;SY)"
    try:
        kernel32 = ctypes.windll.kernel32
        advapi32 = ctypes.windll.advapi32

        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL

        advapi32.GetSecurityDescriptorDacl.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.BOOL),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.BOOL),
        ]
        advapi32.GetSecurityDescriptorDacl.restype = wintypes.BOOL

        advapi32.SetNamedSecurityInfoW.argtypes = [
            wintypes.LPWSTR,
            ctypes.c_int,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        advapi32.SetNamedSecurityInfoW.restype = wintypes.DWORD
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]

        sd = ctypes.c_void_p()
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, ctypes.byref(sd), None
        ):
            return False
        try:
            dacl_present = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            dacl_defaulted = wintypes.BOOL()
            if not advapi32.GetSecurityDescriptorDacl(
                sd, ctypes.byref(dacl_present), ctypes.byref(dacl), ctypes.byref(dacl_defaulted)
            ) or not dacl_present.value:
                return False
            rc = advapi32.SetNamedSecurityInfoW(
                str(p),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                None,
                None,
                dacl,
                None,
            )
            return rc == 0
        finally:
            kernel32.LocalFree(sd)
    except Exception:
        return False


def write_protected_file(path: Path, content: str) -> bool:
    """Atomically write a secret file and harden its ACL before moving into place (avoids CVE-2026-112910)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{p.name}.", dir=str(p.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        hardened = harden_file_dacl(tmp_path)
        os.replace(str(tmp_path), str(p))
        # Re-apply after replace in case target directory semantics altered anything
        hardened = harden_file_dacl(p) or hardened
        return hardened
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def spawn_detached_daemon(cmd: list[str], log_path: Path) -> subprocess.Popen[Any]:
    """Spawn a background daemon that survives Windows Job Object teardown when breakaway is allowed."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with open(log_path, "wb") as log_file:
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": log_file,
            "stderr": log_file,
            "close_fds": True,
        }
        if os.name == "nt":
            base_flags = DETACHED_PROCESS | CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            try:
                return subprocess.Popen(cmd, creationflags=base_flags | CREATE_BREAKAWAY_FROM_JOB, **popen_kwargs)
            except OSError:
                return subprocess.Popen(cmd, creationflags=base_flags, **popen_kwargs)
        return subprocess.Popen(cmd, start_new_session=True, **popen_kwargs)


class ChildJobObject:
    """Windows Job Object with KILL_ON_JOB_CLOSE so daemon exit cleans up child browser processes."""

    def __init__(self) -> None:
        self._handle: int | None = None

    def activate(self) -> bool:
        if os.name != "nt":
            return False
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE,
                ctypes.c_int,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            kernel32.SetInformationJobObject.restype = wintypes.BOOL
            kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            h_job = kernel32.CreateJobObjectW(None, None)
            if not h_job:
                return False
            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            ok_set = kernel32.SetInformationJobObject(
                h_job,
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ok_set:
                kernel32.CloseHandle(h_job)
                return False
            # Assign current daemon process (best-effort: Windows 8+ supports nested jobs)
            ok_assign = kernel32.AssignProcessToJobObject(h_job, kernel32.GetCurrentProcess())
            if not ok_assign:
                kernel32.CloseHandle(h_job)
                return False
            self._handle = int(h_job)
            return True
        except Exception:
            return False

    def close(self) -> None:
        if os.name == "nt" and self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(wintypes.HANDLE(self._handle))
            except Exception:
                pass
            self._handle = None


# Win32 Named Pipe Constants
PIPE_ACCESS_DUPLEX = 0x00000003
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_TYPE_MESSAGE = 0x00000004
PIPE_READMODE_MESSAGE = 0x00000002
PIPE_WAIT = 0x00000000
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


def build_hardened_pipe_sddl(user_sid: str | None = None) -> str | None:
    """Build fail-closed SDDL blocking remote SMB clients and Low-Integrity sandboxed renderers."""
    sid = user_sid or get_current_user_sid()
    if not sid:
        return None
    return f"O:{sid}D:P(A;;GA;;;{sid})(A;;GA;;;SY)S:(ML;;NWNR;;;ME)"


def create_hardened_named_pipe(pipe_name: str, *, max_instances: int = 1, buf_size: int = 65536) -> int | None:
    """Create a Win32 Named Pipe with PIPE_REJECT_REMOTE_CLIENTS and fail-closed SDDL.

    Returns the Win32 HANDLE as an int on success, or None if SDDL/pipe creation fails (fail-closed).
    """
    if os.name != "nt":
        return None
    sddl = build_hardened_pipe_sddl()
    if not sddl:
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        advapi32 = ctypes.windll.advapi32

        class SECURITY_ATTRIBUTES(ctypes.Structure):
            _fields_ = [
                ("nLength", wintypes.DWORD),
                ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL),
            ]

        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.ULONG),
        ]
        advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        kernel32.CreateNamedPipeW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(SECURITY_ATTRIBUTES),
        ]
        kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]

        sd = ctypes.c_void_p()
        if not advapi32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, ctypes.byref(sd), None
        ):
            return None
        try:
            sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), sd, False)
            full_name = pipe_name if pipe_name.startswith(r"\\.\pipe\\") else rf"\\.\pipe\{pipe_name}"
            open_mode = PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE
            pipe_mode = PIPE_TYPE_MESSAGE | PIPE_READMODE_MESSAGE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS
            h = kernel32.CreateNamedPipeW(
                full_name,
                open_mode,
                pipe_mode,
                max_instances,
                buf_size,
                buf_size,
                0,
                ctypes.byref(sa),
            )
            if not h or h == INVALID_HANDLE_VALUE:
                return None
            return int(h)
        finally:
            kernel32.LocalFree(sd)
    except Exception:
        return None
