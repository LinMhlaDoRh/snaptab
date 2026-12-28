using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Forms;

namespace SnapTabUiaWorker;

internal sealed class WinInfo
{
    public long Hwnd { get; set; }
    public int Pid { get; set; }
    public string Proc { get; set; } = "";
    public string Title { get; set; } = "";
    public string ClassName { get; set; } = "";
    public bool Hidden { get; set; }
    public bool Elevated { get; set; }
}

internal sealed class DialogEventRecord
{
    public long Hwnd { get; set; }
    public int Pid { get; set; }
    public string Proc { get; set; } = "";
    public string Title { get; set; } = "";
    public string ClassName { get; set; } = "";
    public string EventType { get; set; } = "";
    public long TimestampMs { get; set; }
}

[ComImport, Guid("2e941141-7f75-4756-ba1d-9decde894a3d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
internal interface IApplicationActivationManager
{
    IntPtr ActivateApplication([In] string appUserModelId, [In] string? arguments, [In] uint options, out uint processId);
}

[ComImport, Guid("45BA127D-10A8-46EA-8AB7-56EA9078943C")]
internal class ApplicationActivationManager { }

internal static class Win32
{
    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);
    public delegate void WinEventDelegate(IntPtr hWinEventHook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint dwEventThread, uint dwmsEventTime);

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
    [DllImport("user32.dll")] public static extern IntPtr GetWindow(IntPtr hWnd, uint uCmd);
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern bool CloseHandle(IntPtr hObject);
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int nIndex);
    [DllImport("user32.dll", SetLastError = true)] public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern bool PostMessageW(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] public static extern IntPtr SetWinEventHook(uint eventMin, uint eventMax, IntPtr hmodWinEventProc, WinEventDelegate lpfnWinEventProc, uint idProcess, uint idThread, uint dwFlags);
    [DllImport("user32.dll")] public static extern bool UnhookWinEvent(IntPtr hWinEventHook);
    [DllImport("user32.dll")] public static extern int GetMessageW(out MSG lpMsg, IntPtr hWnd, uint wMsgFilterMin, uint wMsgFilterMax);
    [DllImport("user32.dll")] public static extern bool TranslateMessage(ref MSG lpMsg);
    [DllImport("user32.dll")] public static extern IntPtr DispatchMessageW(ref MSG lpMsg);

    // Clipboard privacy formats (prevents Win+V Clipboard History & Cloud Sync leakage)
    [DllImport("user32.dll", SetLastError = true)] public static extern bool OpenClipboard(IntPtr hWndNewOwner);
    [DllImport("user32.dll", SetLastError = true)] public static extern bool EmptyClipboard();
    [DllImport("user32.dll", SetLastError = true)] public static extern bool CloseClipboard();
    [DllImport("user32.dll", SetLastError = true)] public static extern IntPtr SetClipboardData(uint uFormat, IntPtr hMem);
    [DllImport("user32.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern uint RegisterClipboardFormat(string lpszFormat);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr GlobalAlloc(uint uFlags, UIntPtr dwBytes);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr GlobalLock(IntPtr hMem);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern bool GlobalUnlock(IntPtr hMem);

    public static readonly IntPtr DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = new(-4);

    public const uint WM_CLOSE = 0x0010;
    public const uint GW_OWNER = 4;
    public const uint EVENT_SYSTEM_FOREGROUND = 0x0003;
    public const uint EVENT_SYSTEM_DIALOGSTART = 0x0010;
    public const uint WINEVENT_OUTOFCONTEXT = 0x0000;

    [StructLayout(LayoutKind.Sequential)]
    public struct MSG
    {
        public IntPtr hwnd;
        public uint message;
        public UIntPtr wParam;
        public IntPtr lParam;
        public uint time;
        public int pt_x;
        public int pt_y;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT
    {
        public uint type;
        public InputUnion u;
    }

    [StructLayout(LayoutKind.Explicit)]
    public struct InputUnion
    {
        [FieldOffset(0)] public MOUSEINPUT mi;
        [FieldOffset(0)] public KEYBDINPUT ki;
        [FieldOffset(0)] public HARDWAREINPUT hi;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct MOUSEINPUT
    {
        public int dx;
        public int dy;
        public uint mouseData;
        public uint dwFlags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct KEYBDINPUT
    {
        public ushort wVk;
        public ushort wScan;
        public uint dwFlags;
        public uint time;
        public UIntPtr dwExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct HARDWAREINPUT
    {
        public uint uMsg;
        public ushort wParamL;
        public ushort wParamH;
    }

    private const uint INPUT_MOUSE = 0;
    private const uint INPUT_KEYBOARD = 1;
    private const uint MOUSEEVENTF_MOVE = 0x0001;
    private const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
    private const uint MOUSEEVENTF_LEFTUP = 0x0004;
    private const uint MOUSEEVENTF_VIRTUALDESK = 0x4000;
    private const uint MOUSEEVENTF_ABSOLUTE = 0x8000;
    private const uint KEYEVENTF_EXTENDEDKEY = 0x0001;
    private const uint KEYEVENTF_KEYUP = 0x0002;
    private const uint KEYEVENTF_UNICODE = 0x0004;
    private const ushort VK_MENU = 0x12;

    private static readonly HashSet<string> SkipClasses = new(StringComparer.OrdinalIgnoreCase)
    {
        "IME", "MSCTFIME UI", "GDI+ Hook Window Class", "tooltips_class32", "ComboLBox",
        "DIEmWin", "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "DummyDWMListenerWindow", "EdgeUiInputTopWndClass",
        "ApplicationManager_ImmersiveShellWindow"
    };

    private static readonly HashSet<string> DialogClasses = new(StringComparer.OrdinalIgnoreCase)
    {
        "#32770",
        "Credential Dialog Xaml Host",
        "OperationStatusWindow",
        "NUIDialog",
        "bosa_sdm_msword",
        "bosa_sdm_XL9",
    };

    public static bool IsDialogClass(string cls)
    {
        if (string.IsNullOrEmpty(cls)) return false;
        if (DialogClasses.Contains(cls)) return true;
        return cls.Contains("Dialog", StringComparison.OrdinalIgnoreCase);
    }

    public static bool IsProcessElevatedBlocked(uint pid)
    {
        IntPtr h = OpenProcess(0x0400, false, pid);
        if (h == IntPtr.Zero) return true;
        CloseHandle(h);
        return false;
    }

    public static string GetProcessNameSafe(uint pid)
    {
        if (pid == 0) return "";
        try { return Process.GetProcessById((int)pid).ProcessName; } catch { return ""; }
    }

    public static string GetWindowTitleSafe(IntPtr hwnd)
    {
        if (hwnd == IntPtr.Zero) return "";
        var sb = new StringBuilder(512);
        return GetWindowText(hwnd, sb, 512) > 0 ? sb.ToString().Trim() : "";
    }

    public static string GetClassNameSafe(IntPtr hwnd)
    {
        if (hwnd == IntPtr.Zero) return "";
        var sb = new StringBuilder(256);
        return GetClassName(hwnd, sb, 256) > 0 ? sb.ToString() : "";
    }

    public static List<WinInfo> FindWindows(bool includeHidden)
    {
        var visible = new List<WinInfo>();
        var hidden = new List<WinInfo>();
        var procNames = new Dictionary<int, string>();
        foreach (var p in Process.GetProcesses())
        {
            try { procNames[p.Id] = p.ProcessName; } catch { }
        }
        var seenVisiblePids = new HashSet<int>();
        var seenKeys = new HashSet<string>(StringComparer.OrdinalIgnoreCase);

        EnumWindows((h, _) =>
        {
            GetWindowThreadProcessId(h, out uint pid);
            if (pid == 0) return true;

            var titleSb = new StringBuilder(512);
            if (GetWindowText(h, titleSb, 512) <= 0) return true;
            string title = titleSb.ToString().Trim();
            if (string.IsNullOrEmpty(title)) return true;

            var clsSb = new StringBuilder(256);
            GetClassName(h, clsSb, 256);
            string cls = clsSb.ToString();
            if (SkipClasses.Contains(cls) ||
                cls.StartsWith(".NET-BroadcastEventWindow", StringComparison.OrdinalIgnoreCase) ||
                cls.Contains("tooltips_class32", StringComparison.OrdinalIgnoreCase))
                return true;
            if (title.Equals("Default IME", StringComparison.OrdinalIgnoreCase) ||
                title.Equals("MSCTFIME UI", StringComparison.OrdinalIgnoreCase) ||
                title.StartsWith("GDI+ Window", StringComparison.OrdinalIgnoreCase))
                return true;

            bool vis = IsWindowVisible(h);
            int style = GetWindowLong(h, -16);
            int exStyle = GetWindowLong(h, -20);
            bool hasCaption = (style & 0x00C00000) == 0x00C00000;
            bool isToolWin = (exStyle & 0x00000080) != 0;
            bool isAppWin = (exStyle & 0x00040000) != 0;

            procNames.TryGetValue((int)pid, out string? proc);
            proc ??= "";
            if (proc.Equals("TextInputHost", StringComparison.OrdinalIgnoreCase) ||
                proc.Equals("SystemSettings", StringComparison.OrdinalIgnoreCase))
                return true;

            string dedup = pid + "|" + title;
            if (!seenKeys.Add(dedup)) return true;

            bool elevated = IsProcessElevatedBlocked(pid);
            if (vis)
            {
                if (isToolWin && !isAppWin) return true;
                seenVisiblePids.Add((int)pid);
                visible.Add(new WinInfo { Hwnd = h.ToInt64(), Pid = (int)pid, Proc = proc, Title = title, ClassName = cls, Hidden = false, Elevated = elevated });
            }
            else if (includeHidden && hasCaption && !isToolWin)
            {
                hidden.Add(new WinInfo { Hwnd = h.ToInt64(), Pid = (int)pid, Proc = proc, Title = title, ClassName = cls, Hidden = true, Elevated = elevated });
            }
            return true;
        }, IntPtr.Zero);

        if (includeHidden)
        {
            foreach (var w in hidden)
            {
                if (!seenVisiblePids.Contains(w.Pid)) visible.Add(w);
            }
        }
        return visible;
    }

    public static WinInfo? MatchWindow(List<WinInfo> wins, string query)
    {
        if (wins.Count == 0) return null;
        string q = (query ?? "").Trim().ToLowerInvariant();
        if (string.IsNullOrEmpty(q))
        {
            IntPtr fg = GetForegroundWindow();
            foreach (var w in wins)
            {
                if (w.Hwnd == fg.ToInt64()) return w;
            }
            foreach (var w in wins)
            {
                if (!w.Hidden) return w;
            }
            return wins[0];
        }
        if (int.TryParse(q, out int qPid))
        {
            foreach (var w in wins) if (w.Pid == qPid) return w;
        }
        foreach (var w in wins)
        {
            if (w.Proc.Equals(q, StringComparison.OrdinalIgnoreCase)) return w;
        }
        foreach (var w in wins)
        {
            if (w.Title.Contains(q, StringComparison.OrdinalIgnoreCase) ||
                w.Proc.Contains(q, StringComparison.OrdinalIgnoreCase))
                return w;
        }
        return null;
    }

    public static void ForceForeground(IntPtr hwnd)
    {
        if (IsIconic(hwnd) || !IsWindowVisible(hwnd))
        {
            ShowWindow(hwnd, 9); // SW_RESTORE
            ShowWindow(hwnd, 5); // SW_SHOW
        }
        IntPtr fg = GetForegroundWindow();
        uint curTid = GetCurrentThreadId();
        uint fgTid = fg != IntPtr.Zero ? GetWindowThreadProcessId(fg, out _) : 0;
        if (fgTid != 0 && fgTid != curTid) AttachThreadInput(curTid, fgTid, true);

        // Synthetic Alt tap bypasses Windows 11 FOREGROUND_LOCK_TIMEOUT taskbar-flash restriction
        var altTap = new INPUT[]
        {
            new() { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = VK_MENU, dwFlags = 0 } } },
            new() { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = VK_MENU, dwFlags = KEYEVENTF_KEYUP } } },
        };
        SendInput((uint)altTap.Length, altTap, Marshal.SizeOf<INPUT>());

        BringWindowToTop(hwnd);
        SetForegroundWindow(hwnd);
        if (fgTid != 0 && fgTid != curTid) AttachThreadInput(curTid, fgTid, false);
    }

    public static void ClickAt(int x, int y)
    {
        int vx = GetSystemMetrics(76); // SM_XVIRTUALSCREEN
        int vy = GetSystemMetrics(77); // SM_YVIRTUALSCREEN
        int vw = Math.Max(1, GetSystemMetrics(78)); // SM_CXVIRTUALSCREEN
        int vh = Math.Max(1, GetSystemMetrics(79)); // SM_CYVIRTUALSCREEN

        int nx = (int)Math.Round(((x - vx) * 65535.0) / Math.Max(1, vw - 1));
        int ny = (int)Math.Round(((y - vy) * 65535.0) / Math.Max(1, vh - 1));

        var inputs = new INPUT[]
        {
            new() { type = INPUT_MOUSE, u = new InputUnion { mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } } },
            new() { type = INPUT_MOUSE, u = new InputUnion { mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } } },
            new() { type = INPUT_MOUSE, u = new InputUnion { mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } } },
        };
        SendInput((uint)inputs.Length, inputs, Marshal.SizeOf<INPUT>());
    }

    private static readonly Dictionary<string, (ushort vk, bool ext)> NamedVks = new(StringComparer.OrdinalIgnoreCase)
    {
        ["enter"] = (0x0D, false), ["return"] = (0x0D, false),
        ["tab"] = (0x09, false),
        ["esc"] = (0x1B, false), ["escape"] = (0x1B, false),
        ["space"] = (0x20, false),
        ["backspace"] = (0x08, false), ["bs"] = (0x08, false),
        ["delete"] = (0x2E, true), ["del"] = (0x2E, true),
        ["insert"] = (0x2D, true), ["ins"] = (0x2D, true),
        ["home"] = (0x24, true), ["end"] = (0x23, true),
        ["pageup"] = (0x21, true), ["pgup"] = (0x21, true),
        ["pagedown"] = (0x22, true), ["pgdn"] = (0x22, true),
        ["up"] = (0x26, true), ["down"] = (0x28, true),
        ["left"] = (0x25, true), ["right"] = (0x27, true),
        ["f1"] = (0x70, false), ["f2"] = (0x71, false), ["f3"] = (0x72, false), ["f4"] = (0x73, false),
        ["f5"] = (0x74, false), ["f6"] = (0x75, false), ["f7"] = (0x76, false), ["f8"] = (0x77, false),
        ["f9"] = (0x78, false), ["f10"] = (0x79, false), ["f11"] = (0x7A, false), ["f12"] = (0x7B, false),
    };

    private static readonly Dictionary<string, ushort> ModVks = new(StringComparer.OrdinalIgnoreCase)
    {
        ["ctrl"] = 0x11, ["control"] = 0x11,
        ["alt"] = 0x12,
        ["shift"] = 0x10,
        ["win"] = 0x5B, ["meta"] = 0x5B,
    };

    public static void SendUnicodeText(string text)
    {
        if (string.IsNullOrEmpty(text)) return;
        var list = new List<INPUT>(text.Length * 2);
        foreach (char ch in text)
        {
            list.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wScan = ch, dwFlags = KEYEVENTF_UNICODE } } });
            list.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wScan = ch, dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP } } });
        }
        SendInput((uint)list.Count, list.ToArray(), Marshal.SizeOf<INPUT>());
    }

    public static bool SendKeySpec(string spec)
    {
        if (string.IsNullOrEmpty(spec)) return false;
        string trimmed = spec.Trim();

        // Single named key (e.g. "Enter", "Esc", "F5")
        if (NamedVks.TryGetValue(trimmed, out var single))
        {
            uint flags = single.ext ? KEYEVENTF_EXTENDEDKEY : 0;
            var inp = new INPUT[]
            {
                new() { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = single.vk, dwFlags = flags } } },
                new() { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = single.vk, dwFlags = flags | KEYEVENTF_KEYUP } } },
            };
            SendInput((uint)inp.Length, inp, Marshal.SizeOf<INPUT>());
            return true;
        }

        // Chord like Ctrl+S, Ctrl+Shift+T, Alt+F4
        if (trimmed.Contains('+'))
        {
            string[] parts = trimmed.Split('+', StringSplitOptions.RemoveEmptyEntries);
            var mods = new List<ushort>();
            for (int i = 0; i < parts.Length - 1; i++)
            {
                if (ModVks.TryGetValue(parts[i].Trim(), out ushort mvk))
                {
                    mods.Add(mvk);
                }
                else
                {
                    // Not a modifier chord; send literal text via Unicode SendInput
                    SendUnicodeText(spec);
                    return true;
                }
            }
            string last = parts[^1].Trim();
            ushort mainVk = 0;
            bool mainExt = false;
            if (NamedVks.TryGetValue(last, out var nv))
            {
                mainVk = nv.vk;
                mainExt = nv.ext;
            }
            else if (last.Length == 1)
            {
                char c = char.ToUpperInvariant(last[0]);
                if ((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))
                {
                    mainVk = c;
                }
            }
            if (mainVk != 0 && mods.Count > 0)
            {
                var seq = new List<INPUT>();
                foreach (ushort m in mods)
                    seq.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = m, dwFlags = 0 } } });
                uint mf = mainExt ? KEYEVENTF_EXTENDEDKEY : 0;
                seq.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = mainVk, dwFlags = mf } } });
                seq.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = mainVk, dwFlags = mf | KEYEVENTF_KEYUP } } });
                for (int i = mods.Count - 1; i >= 0; i--)
                    seq.Add(new INPUT { type = INPUT_KEYBOARD, u = new InputUnion { ki = new KEYBDINPUT { wVk = mods[i], dwFlags = KEYEVENTF_KEYUP } } });
                SendInput((uint)seq.Count, seq.ToArray(), Marshal.SizeOf<INPUT>());
                return true;
            }
        }

        // Default: layout- and CJK-safe Unicode SendInput
        SendUnicodeText(spec);
        return true;
    }

    public static bool SetClipboardSecret(string text)
    {
        if (!OpenClipboard(IntPtr.Zero)) return false;
        try
        {
            EmptyClipboard();
            // CF_UNICODETEXT = 13
            byte[] bytes = Encoding.Unicode.GetBytes(text + "\0");
            IntPtr hText = GlobalAlloc(0x0002, (UIntPtr)bytes.Length); // GMEM_MOVEABLE
            if (hText == IntPtr.Zero) return false;
            IntPtr pText = GlobalLock(hText);
            Marshal.Copy(bytes, 0, pText, bytes.Length);
            GlobalUnlock(hText);
            SetClipboardData(13, hText);

            // Privacy formats blocking Win+V Clipboard History, monitors, and Cloud Clipboard Sync
            SetDwordClipboardFormat("ExcludeClipboardContentFromMonitorProcessing", 1);
            SetDwordClipboardFormat("Clipboard Viewer Ignore", 1);
            SetDwordClipboardFormat("CanIncludeInClipboardHistory", 0);
            SetDwordClipboardFormat("CanUploadToCloudClipboard", 0);
            return true;
        }
        finally
        {
            CloseClipboard();
        }
    }

    private static void SetDwordClipboardFormat(string formatName, uint val)
    {
        uint fmt = RegisterClipboardFormat(formatName);
        if (fmt == 0) return;
        IntPtr hMem = GlobalAlloc(0x0002, (UIntPtr)4);
        if (hMem == IntPtr.Zero) return;
        IntPtr p = GlobalLock(hMem);
        Marshal.WriteInt32(p, unchecked((int)val));
        GlobalUnlock(hMem);
        SetClipboardData(fmt, hMem);
    }
}

internal static class DialogWatcher
{
    private static readonly object LockObj = new();
    private static readonly List<DialogEventRecord> Recent = new();
    private static Win32.WinEventDelegate? _rootedCallback;
    private static Thread? _pumpThread;
    public static bool Active { get; private set; }

    public static void Start()
    {
        if (_pumpThread != null) return;
        _rootedCallback = OnWinEvent; // Statically rooted to prevent CallbackOnCollectedDelegate
        _pumpThread = new Thread(() =>
        {
            IntPtr hDialog = Win32.SetWinEventHook(
                Win32.EVENT_SYSTEM_DIALOGSTART,
                Win32.EVENT_SYSTEM_DIALOGSTART,
                IntPtr.Zero,
                _rootedCallback,
                0,
                0,
                Win32.WINEVENT_OUTOFCONTEXT
            );
            IntPtr hFg = Win32.SetWinEventHook(
                Win32.EVENT_SYSTEM_FOREGROUND,
                Win32.EVENT_SYSTEM_FOREGROUND,
                IntPtr.Zero,
                _rootedCallback,
                0,
                0,
                Win32.WINEVENT_OUTOFCONTEXT
            );
            Active = (hDialog != IntPtr.Zero || hFg != IntPtr.Zero);
            try
            {
                while (Win32.GetMessageW(out var msg, IntPtr.Zero, 0, 0) > 0)
                {
                    Win32.TranslateMessage(ref msg);
                    Win32.DispatchMessageW(ref msg);
                }
            }
            finally
            {
                if (hDialog != IntPtr.Zero) Win32.UnhookWinEvent(hDialog);
                if (hFg != IntPtr.Zero) Win32.UnhookWinEvent(hFg);
            }
        })
        {
            IsBackground = true,
            Name = "SnapTabWinEventPump",
        };
        _pumpThread.SetApartmentState(ApartmentState.STA);
        _pumpThread.Start();
    }

    private static void OnWinEvent(IntPtr hWinEventHook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint dwEventThread, uint dwmsEventTime)
    {
        if (hwnd == IntPtr.Zero) return;
        string cls = Win32.GetClassNameSafe(hwnd);
        if (eventType == Win32.EVENT_SYSTEM_FOREGROUND && !Win32.IsDialogClass(cls)) return;
        Win32.GetWindowThreadProcessId(hwnd, out uint pid);
        var rec = new DialogEventRecord
        {
            Hwnd = hwnd.ToInt64(),
            Pid = (int)pid,
            Proc = Win32.GetProcessNameSafe(pid),
            Title = Win32.GetWindowTitleSafe(hwnd),
            ClassName = cls,
            EventType = eventType == Win32.EVENT_SYSTEM_DIALOGSTART ? "dialog_start" : "foreground_dialog",
            TimestampMs = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
        };
        lock (LockObj)
        {
            Recent.Add(rec);
            if (Recent.Count > 16) Recent.RemoveAt(0);
        }
    }

    public static List<DialogEventRecord> SnapshotRecent(long sinceMs = 0)
    {
        lock (LockObj)
        {
            var outList = new List<DialogEventRecord>();
            foreach (var r in Recent)
            {
                if (sinceMs <= 0 || r.TimestampMs >= sinceMs) outList.Add(r);
            }
            return outList;
        }
    }
}

internal static class Program
{
    private static readonly Dictionary<string, string> ShortMap = new(StringComparer.Ordinal)
    {
        ["Button"] = "btn",
        ["Edit"] = "edit",
        ["Document"] = "doc",
        ["CheckBox"] = "chk",
        ["RadioButton"] = "radio",
        ["ComboBox"] = "sel",
        ["MenuItem"] = "menu",
        ["TabItem"] = "tab",
        ["Hyperlink"] = "link",
        ["ListItem"] = "item",
        ["TreeItem"] = "tree",
        ["Slider"] = "slider",
    };

    private static readonly Dictionary<string, string> KnownUwpAumids = new(StringComparer.OrdinalIgnoreCase)
    {
        ["calc"] = "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
        ["calculator"] = "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
        ["settings"] = "windows.immersivecontrolpanel_cw5n1h2txyewy!microsoft.windows.immersivecontrolpanel",
    };

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        WriteIndented = false,
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    private static string CleanSpace(string? s)
    {
        if (string.IsNullOrWhiteSpace(s)) return "";
        var sb = new StringBuilder(s.Length);
        bool prevSpace = false;
        foreach (char c in s.Trim())
        {
            if (char.IsWhiteSpace(c))
            {
                if (!prevSpace) { sb.Append(' '); prevSpace = true; }
            }
            else
            {
                sb.Append(c);
                prevSpace = false;
            }
        }
        return sb.ToString();
    }

    private static JsonObject HandleWindows(JsonObject p)
    {
        bool includeHidden = p["include_hidden"]?.GetValue<bool>() ?? true;
        var wins = Win32.FindWindows(includeHidden);
        var arr = new JsonArray();
        for (int i = 0; i < wins.Count; i++)
        {
            var w = wins[i];
            arr.Add(new JsonObject
            {
                ["index"] = i,
                ["hwnd"] = w.Hwnd,
                ["pid"] = w.Pid,
                ["proc"] = w.Proc,
                ["title"] = w.Title,
                ["class_name"] = w.ClassName,
                ["hidden"] = w.Hidden,
                ["elevated"] = w.Elevated,
            });
        }
        return new JsonObject { ["ok"] = true, ["windows"] = arr, ["worker"] = "dotnet-uia" };
    }

    private static JsonObject HandleFocus(JsonObject p)
    {
        string q = (p["window"]?.GetValue<string>() ?? "").Trim();
        if (string.IsNullOrEmpty(q))
            return new JsonObject { ["ok"] = false, ["error"] = "Missing window name/PID to focus" };

        var wins = Win32.FindWindows(true);
        var w = Win32.MatchWindow(wins, q);
        if (w == null)
            return new JsonObject { ["ok"] = false, ["error"] = $"No open or tray window matching '{q}'" };
        if (w.Elevated)
            return new JsonObject
            {
                ["ok"] = false,
                ["code"] = "UIPI_ELEVATION_REQUIRED",
                ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is running elevated as Administrator (Windows UIPI blocks non-elevated control).",
            };

        Win32.ForceForeground(new IntPtr(w.Hwnd));
        return new JsonObject
        {
            ["ok"] = true,
            ["pid"] = w.Pid,
            ["proc"] = w.Proc,
            ["title"] = w.Title,
            ["restored_from_tray"] = w.Hidden,
            ["worker"] = "dotnet-uia",
        };
    }

    private static JsonObject HandleLaunch(JsonObject p)
    {
        string target = (p["target"]?.GetValue<string>() ?? "").Trim();
        if (string.IsNullOrEmpty(target))
            return new JsonObject { ["ok"] = false, ["error"] = "Missing app name or executable to launch" };

        string? aumid = target.Contains('!') ? target : (KnownUwpAumids.TryGetValue(target, out string? mapped) ? mapped : null);
        if (!string.IsNullOrEmpty(aumid))
        {
            try
            {
                var mgr = (IApplicationActivationManager)new ApplicationActivationManager();
                mgr.ActivateApplication(aumid, null, 0, out uint pid);
                return new JsonObject
                {
                    ["ok"] = true,
                    ["launched"] = target,
                    ["aumid"] = aumid,
                    ["pid"] = (int)pid,
                    ["method"] = "uwp-activation",
                    ["worker"] = "dotnet-uia",
                };
            }
            catch
            {
                // Fall through to Process.Start
            }
        }

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = target,
                UseShellExecute = true,
            };
            var proc = Process.Start(psi);
            return new JsonObject
            {
                ["ok"] = true,
                ["launched"] = target,
                ["pid"] = proc?.Id ?? 0,
                ["method"] = "process-start",
                ["worker"] = "dotnet-uia",
            };
        }
        catch (Exception ex)
        {
            return new JsonObject { ["ok"] = false, ["error"] = $"Could not launch '{target}': {ex.Message}" };
        }
    }

    private static JsonObject HandleClose(JsonObject p)
    {
        string q = (p["window"]?.GetValue<string>() ?? "").Trim();
        if (string.IsNullOrEmpty(q))
            return new JsonObject { ["ok"] = false, ["error"] = "Missing window name/PID to close" };

        var wins = Win32.FindWindows(true);
        var w = Win32.MatchWindow(wins, q);
        if (w == null)
            return new JsonObject { ["ok"] = false, ["error"] = $"No open window matching '{q}'" };
        if (w.Elevated)
            return new JsonObject
            {
                ["ok"] = false,
                ["code"] = "UIPI_ELEVATION_REQUIRED",
                ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is elevated (UIPI blocks close).",
            };

        var hwnd = new IntPtr(w.Hwnd);
        string method = "wm-close";
        bool closed = false;
        try
        {
            var el = AutomationElement.FromHandle(hwnd);
            if (el.TryGetCurrentPattern(WindowPattern.Pattern, out object? wpObj) && wpObj is WindowPattern wp)
            {
                wp.Close();
                closed = true;
                method = "uia-window-close";
            }
        }
        catch { }

        if (!closed)
        {
            closed = Win32.PostMessageW(hwnd, Win32.WM_CLOSE, IntPtr.Zero, IntPtr.Zero);
            method = "wm-close";
        }

        return new JsonObject
        {
            ["ok"] = true,
            ["closed"] = closed,
            ["pid"] = w.Pid,
            ["proc"] = w.Proc,
            ["title"] = w.Title,
            ["method"] = method,
            ["worker"] = "dotnet-uia",
        };
    }

    private static JsonObject HandleKeys(JsonObject p)
    {
        string keys = p["keys"]?.GetValue<string>() ?? "";
        if (string.IsNullOrEmpty(keys))
            return new JsonObject { ["ok"] = false, ["error"] = "Missing keys to send" };

        string winQ = (p["window"]?.GetValue<string>() ?? "").Trim();
        if (!string.IsNullOrEmpty(winQ))
        {
            var wins = Win32.FindWindows(true);
            var w = Win32.MatchWindow(wins, winQ);
            if (w == null)
                return new JsonObject { ["ok"] = false, ["error"] = $"No open window matching '{winQ}'" };
            if (w.Elevated)
                return new JsonObject
                {
                    ["ok"] = false,
                    ["code"] = "UIPI_ELEVATION_REQUIRED",
                    ["error"] = $"Target '{w.Proc}' is elevated as Administrator (Windows UIPI blocks non-elevated keys).",
                };
            Win32.ForceForeground(new IntPtr(w.Hwnd));
            Thread.Sleep(50);
        }

        bool ok = Win32.SendKeySpec(keys);
        return new JsonObject
        {
            ["ok"] = ok,
            ["sent"] = keys,
            ["method"] = "win32-sendinput",
            ["worker"] = "dotnet-uia",
        };
    }

    private static JsonObject SnapHandle(IntPtr hwnd, string title, int pid, string proc, int limit, string only, string matchQ, string refPrefix = "")
    {
        var sw = Stopwatch.StartNew();
        AutomationElement targetEl;
        try
        {
            targetEl = AutomationElement.FromHandle(hwnd);
        }
        catch (Exception ex)
        {
            return new JsonObject { ["ok"] = false, ["error"] = $"UIA FromHandle failed: {ex.Message}" };
        }

        var cr = new CacheRequest
        {
            TreeScope = TreeScope.Element,
            AutomationElementMode = AutomationElementMode.None,
        };
        cr.Add(AutomationElement.ControlTypeProperty);
        cr.Add(AutomationElement.NameProperty);
        cr.Add(AutomationElement.AutomationIdProperty);
        cr.Add(AutomationElement.BoundingRectangleProperty);
        cr.Add(AutomationElement.IsEnabledProperty);
        cr.Add(AutomationElement.IsPasswordProperty);
        cr.Add(ValuePattern.Pattern);
        cr.Add(ValuePattern.ValueProperty);

        var findCond = new PropertyCondition(AutomationElement.IsOffscreenProperty, false);
        AutomationElementCollection all;
        using (cr.Activate())
        {
            all = targetEl.FindAll(TreeScope.Descendants, findCond);
        }

        var items = new JsonArray();
        int total = 0;
        int refIdx = 0;

        for (int i = 0; i < all.Count; i++)
        {
            var el = all[i];
            try
            {
                string ctFull = el.Cached.ControlType?.ProgrammaticName ?? "";
                string ct = ctFull.StartsWith("ControlType.", StringComparison.Ordinal) ? ctFull[12..] : ctFull;
                if (!ShortMap.TryGetValue(ct, out string? tag)) continue;
                total++;
                if (items.Count >= limit) continue;
                if (only == "buttons" && tag is not ("btn" or "menu" or "tab")) continue;
                if (only == "inputs" && tag is not ("edit" or "sel" or "chk" or "radio" or "doc")) continue;
                if (only == "menus" && tag != "menu") continue;

                string name = CleanSpace(el.Cached.Name);
                string aid = CleanSpace(el.Cached.AutomationId);
                bool isPassword = el.Cached.IsPassword;
                string val = "";
                if (!isPassword && el.TryGetCachedPattern(ValuePattern.Pattern, out object? vpObj) && vpObj is ValuePattern vp)
                {
                    try { val = CleanSpace(vp.Cached.Value); } catch { }
                }

                if (string.IsNullOrEmpty(name) && string.IsNullOrEmpty(aid) && tag is not ("edit" or "doc" or "sel"))
                    continue;

                if (!string.IsNullOrEmpty(matchQ))
                {
                    string hay = $"{name} {aid} {val} {tag}".ToLowerInvariant();
                    if (!hay.Contains(matchQ, StringComparison.Ordinal)) continue;
                }

                Rect rect = el.Cached.BoundingRectangle;
                if (rect.IsEmpty || double.IsNaN(rect.Width) || rect.Width < 2 || rect.Height < 2) continue;

                refIdx++;
                int cx = (int)(rect.Left + rect.Width / 2.0);
                int cy = (int)(rect.Top + rect.Height / 2.0);

                var item = new JsonObject
                {
                    ["ref"] = string.IsNullOrEmpty(refPrefix) ? (JsonNode)refIdx : (JsonNode)$"{refPrefix}{refIdx}",
                    ["tag"] = tag,
                    ["control_type"] = ct,
                    ["label"] = name.Length > 60 ? name[..59] + "…" : name,
                    ["automation_id"] = aid,
                    ["cx"] = cx,
                    ["cy"] = cy,
                };
                if (isPassword)
                {
                    item["is_password"] = true;
                }
                else if (!string.IsNullOrEmpty(val))
                {
                    item["value"] = val.Length > 40 ? val[..39] + "…" : val;
                }
                if (!el.Cached.IsEnabled)
                {
                    item["disabled"] = true;
                }
                items.Add(item);
            }
            catch
            {
                continue;
            }
        }
        sw.Stop();

        return new JsonObject
        {
            ["ok"] = true,
            ["title"] = title,
            ["url"] = $"app://{proc} (pid={pid})",
            ["pid"] = pid,
            ["proc"] = proc,
            ["worker"] = "dotnet-uia",
            ["uia_ms"] = Math.Round(sw.Elapsed.TotalMilliseconds, 1),
            ["total_found"] = total,
            ["shown"] = items.Count,
            ["items"] = items,
        };
    }

    private static JsonObject HandleSnap(JsonObject p)
    {
        string q = p["window"]?.GetValue<string>() ?? "";
        int limit = p["limit"]?.GetValue<int>() ?? 60;
        string only = (p["only"]?.GetValue<string>() ?? "").Trim().ToLowerInvariant();
        string matchQ = (p["match"]?.GetValue<string>() ?? "").Trim().ToLowerInvariant();
        string refPrefix = (p["ref_prefix"]?.GetValue<string>() ?? "").Trim();

        var wins = Win32.FindWindows(true);
        var w = Win32.MatchWindow(wins, q);
        if (w == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = string.IsNullOrEmpty(q) ? "No active window found" : $"No window matching '{q}'" };
        }
        if (w.Elevated)
        {
            return new JsonObject
            {
                ["ok"] = false,
                ["code"] = "UIPI_ELEVATION_REQUIRED",
                ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is running elevated as Administrator (Windows UIPI blocks non-elevated UIA).",
            };
        }

        var hwnd = new IntPtr(w.Hwnd);
        if (w.Hidden)
        {
            Win32.ForceForeground(hwnd);
            Thread.Sleep(150);
        }

        return SnapHandle(hwnd, w.Title, w.Pid, w.Proc, limit, only, matchQ, refPrefix);
    }

    private static JsonObject HandleForegroundCheck(JsonObject p)
    {
        bool snapIfDialog = p["snap_if_dialog"]?.GetValue<bool>() ?? true;
        int limit = p["limit"]?.GetValue<int>() ?? 30;
        long sinceMs = p["since_ms"]?.GetValue<long>() ?? 0;

        IntPtr fg = Win32.GetForegroundWindow();
        Win32.GetWindowThreadProcessId(fg, out uint fgPid);
        string fgProc = Win32.GetProcessNameSafe(fgPid);
        string fgTitle = Win32.GetWindowTitleSafe(fg);
        string fgCls = Win32.GetClassNameSafe(fg);
        IntPtr owner = fg != IntPtr.Zero ? Win32.GetWindow(fg, Win32.GW_OWNER) : IntPtr.Zero;
        uint ownerPid = 0;
        string ownerProc = "";
        if (owner != IntPtr.Zero)
        {
            Win32.GetWindowThreadProcessId(owner, out ownerPid);
            ownerProc = Win32.GetProcessNameSafe(ownerPid);
        }
        bool isDialog = Win32.IsDialogClass(fgCls);

        var recentArr = new JsonArray();
        foreach (var ev in DialogWatcher.SnapshotRecent(sinceMs))
        {
            recentArr.Add(new JsonObject
            {
                ["hwnd"] = ev.Hwnd,
                ["pid"] = ev.Pid,
                ["proc"] = ev.Proc,
                ["title"] = ev.Title,
                ["class_name"] = ev.ClassName,
                ["event_type"] = ev.EventType,
                ["timestamp_ms"] = ev.TimestampMs,
            });
        }

        var res = new JsonObject
        {
            ["ok"] = true,
            ["hwnd"] = fg.ToInt64(),
            ["pid"] = (int)fgPid,
            ["proc"] = fgProc,
            ["title"] = fgTitle,
            ["class_name"] = fgCls,
            ["is_dialog"] = isDialog,
            ["owner_pid"] = (int)ownerPid,
            ["owner_proc"] = ownerProc,
            ["hook_active"] = DialogWatcher.Active,
            ["recent_dialogs"] = recentArr,
            ["worker"] = "dotnet-uia",
        };

        if (isDialog && snapIfDialog && fg != IntPtr.Zero && !Win32.IsProcessElevatedBlocked(fgPid))
        {
            res["dialog_snap"] = SnapHandle(fg, fgTitle, (int)fgPid, fgProc, limit, "", "", "d");
        }
        return res;
    }

    private static JsonObject HandleInteract(JsonObject p)
    {
        string action = p["action"]?.GetValue<string>() ?? "click";
        string q = p["window"]?.GetValue<string>() ?? "";
        string wantName = p["want_name"]?.GetValue<string>() ?? "";
        string wantAid = p["want_aid"]?.GetValue<string>() ?? "";
        string wantCt = p["want_ct"]?.GetValue<string>() ?? "";
        int cx = p["cx"]?.GetValue<int>() ?? 0;
        int cy = p["cy"]?.GetValue<int>() ?? 0;
        string fillText = p["text"]?.GetValue<string>() ?? "";
        bool submit = p["submit"]?.GetValue<bool>() ?? false;
        bool focusFirst = p["focus_first"]?.GetValue<bool>() ?? false;

        var wins = Win32.FindWindows(true);
        var w = Win32.MatchWindow(wins, q);
        if (w == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "Target window not found" };
        }
        if (w.Elevated)
        {
            return new JsonObject { ["ok"] = false, ["code"] = "UIPI_ELEVATION_REQUIRED", ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is elevated (UIPI blocked)." };
        }

        var hwnd = new IntPtr(w.Hwnd);
        if (focusFirst || w.Hidden)
        {
            Win32.ForceForeground(hwnd);
            if (w.Hidden) Thread.Sleep(150);
        }

        AutomationElement targetWin = AutomationElement.FromHandle(hwnd);
        AutomationElement? hit = null;

        var cr = new CacheRequest
        {
            TreeScope = TreeScope.Element,
            AutomationElementMode = AutomationElementMode.Full,
        };
        cr.Add(AutomationElement.AutomationIdProperty);
        cr.Add(AutomationElement.NameProperty);
        cr.Add(AutomationElement.ControlTypeProperty);

        var visCond = new PropertyCondition(AutomationElement.IsOffscreenProperty, false);
        using (cr.Activate())
        {
            if (!string.IsNullOrEmpty(wantAid))
            {
                var aidCond = new PropertyCondition(AutomationElement.AutomationIdProperty, wantAid);
                var aidAll = targetWin.FindAll(TreeScope.Descendants, new AndCondition(aidCond, visCond));
                for (int i = 0; i < aidAll.Count; i++)
                {
                    var el = aidAll[i];
                    try
                    {
                        string ctFull = el.Cached.ControlType?.ProgrammaticName ?? "";
                        string ct = ctFull.StartsWith("ControlType.", StringComparison.Ordinal) ? ctFull[12..] : ctFull;
                        if (string.IsNullOrEmpty(wantCt) || ct == wantCt) { hit = el; break; }
                    }
                    catch { }
                }
            }
            if (hit == null && !string.IsNullOrEmpty(wantName))
            {
                var all = targetWin.FindAll(TreeScope.Descendants, visCond);
                for (int i = 0; i < all.Count; i++)
                {
                    var el = all[i];
                    try
                    {
                        string nm = CleanSpace(el.Cached.Name);
                        if (nm.Equals(wantName, StringComparison.Ordinal) ||
                            (nm.Contains(wantName, StringComparison.OrdinalIgnoreCase) && string.IsNullOrEmpty(wantAid)))
                        {
                            string ctFull = el.Cached.ControlType?.ProgrammaticName ?? "";
                            string ct = ctFull.StartsWith("ControlType.", StringComparison.Ordinal) ? ctFull[12..] : ctFull;
                            if (string.IsNullOrEmpty(wantCt) || ct == wantCt) { hit = el; break; }
                        }
                    }
                    catch { }
                }
            }
        }

        if (action == "click")
        {
            if (hit != null)
            {
                // Headless UIA control patterns execute without hijacking foreground cursor
                if (hit.TryGetCurrentPattern(InvokePattern.Pattern, out object? ipObj) && ipObj is InvokePattern ip)
                {
                    ip.Invoke();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-invoke", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
                }
                if (hit.TryGetCurrentPattern(TogglePattern.Pattern, out object? tpObj) && tpObj is TogglePattern tp)
                {
                    tp.Toggle();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-toggle", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
                }
                if (hit.TryGetCurrentPattern(SelectionItemPattern.Pattern, out object? spObj) && spObj is SelectionItemPattern sp)
                {
                    sp.Select();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-select", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
                }
                Win32.ForceForeground(hwnd);
                Rect r = hit.Current.BoundingRectangle;
                Win32.ClickAt((int)(r.Left + r.Width / 2.0), (int)(r.Top + r.Height / 2.0));
                return new JsonObject { ["ok"] = true, ["method"] = "rect-click", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
            }
            if (cx > 0 && cy > 0)
            {
                Win32.ForceForeground(hwnd);
                Win32.ClickAt(cx, cy);
                return new JsonObject { ["ok"] = true, ["method"] = "cached-rect-click", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
            }
            return new JsonObject { ["ok"] = false, ["error"] = $"Control not found: {wantName}" };
        }

        if (action == "fill")
        {
            if (hit == null)
            {
                return new JsonObject { ["ok"] = false, ["error"] = $"Input control not found: {wantName}" };
            }
            if (hit.TryGetCurrentPattern(ValuePattern.Pattern, out object? vpObj) && vpObj is ValuePattern vp)
            {
                vp.SetValue(fillText);
                if (submit)
                {
                    Win32.ForceForeground(hwnd);
                    hit.SetFocus();
                    Win32.SendKeySpec("Enter");
                }
                return new JsonObject { ["ok"] = true, ["method"] = "uia-value", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
            }
            Win32.ForceForeground(hwnd);
            hit.SetFocus();
            Thread.Sleep(40);
            Win32.SendKeySpec("Ctrl+a");
            Win32.SendUnicodeText(fillText);
            if (submit) Win32.SendKeySpec("Enter");
            return new JsonObject { ["ok"] = true, ["method"] = "focus-sendinput", ["window_title"] = w.Title, ["target"] = wantName, ["worker"] = "dotnet-uia" };
        }

        return new JsonObject { ["ok"] = false, ["error"] = $"Unknown interact action: {action}" };
    }

    [STAThread]
    public static int Main()
    {
        try { Win32.SetProcessDpiAwarenessContext(Win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2); } catch { }
        DialogWatcher.Start();
        Console.InputEncoding = Encoding.UTF8;
        Console.OutputEncoding = Encoding.UTF8;

        // Emit ready banner immediately so caller knows worker is warm
        Console.WriteLine(new JsonObject
        {
            ["ok"] = true,
            ["ready"] = true,
            ["worker"] = "dotnet-uia",
            ["pid"] = Environment.ProcessId,
            ["dialog_hook"] = true,
        }.ToJsonString(JsonOpts));
        Console.Out.Flush();

        string? line;
        while ((line = Console.ReadLine()) != null)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            JsonObject resp;
            try
            {
                var req = JsonNode.Parse(line)?.AsObject();
                string op = req?["op"]?.GetValue<string>() ?? "";
                var p = req?["params"]?.AsObject() ?? new JsonObject();
                if (op == "quit")
                {
                    Console.WriteLine("{\"ok\":true,\"bye\":true}");
                    Console.Out.Flush();
                    break;
                }
                resp = op switch
                {
                    "ping" => new JsonObject { ["ok"] = true, ["worker"] = "dotnet-uia", ["pid"] = Environment.ProcessId, ["hook_active"] = DialogWatcher.Active },
                    "windows" => HandleWindows(p),
                    "focus" => HandleFocus(p),
                    "launch" => HandleLaunch(p),
                    "close" => HandleClose(p),
                    "keys" => HandleKeys(p),
                    "snap" => HandleSnap(p),
                    "interact" => HandleInteract(p),
                    "foreground_check" => HandleForegroundCheck(p),
                    "clipboard_secret" => new JsonObject
                    {
                        ["ok"] = Win32.SetClipboardSecret(p["text"]?.GetValue<string>() ?? ""),
                        ["privacy_flags"] = true,
                    },
                    _ => new JsonObject { ["ok"] = false, ["error"] = $"Unknown worker op: {op}" },
                };
            }
            catch (Exception ex)
            {
                resp = new JsonObject { ["ok"] = false, ["error"] = ex.Message };
            }
            Console.WriteLine(resp.ToJsonString(JsonOpts));
            Console.Out.Flush();
        }
        return 0;
    }
}
