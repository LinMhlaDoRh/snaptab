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
    public bool Hidden { get; set; }
    public bool Elevated { get; set; }
}

internal static class Win32
{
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
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] public static extern int GetSystemMetrics(int nIndex);
    [DllImport("user32.dll", SetLastError = true)] public static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);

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

    [StructLayout(LayoutKind.Sequential)]
    public struct INPUT
    {
        public uint type;
        public MOUSEINPUT mi;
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

    private const uint INPUT_MOUSE = 0;
    private const uint MOUSEEVENTF_MOVE = 0x0001;
    private const uint MOUSEEVENTF_LEFTDOWN = 0x0002;
    private const uint MOUSEEVENTF_LEFTUP = 0x0004;
    private const uint MOUSEEVENTF_VIRTUALDESK = 0x4000;
    private const uint MOUSEEVENTF_ABSOLUTE = 0x8000;

    private static readonly HashSet<string> SkipClasses = new(StringComparer.OrdinalIgnoreCase)
    {
        "IME", "MSCTFIME UI", "GDI+ Hook Window Class", "tooltips_class32", "ComboLBox",
        "DIEmWin", "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "DummyDWMListenerWindow", "EdgeUiInputTopWndClass",
        "ApplicationManager_ImmersiveShellWindow"
    };

    public static bool IsProcessElevatedBlocked(uint pid)
    {
        IntPtr h = OpenProcess(0x0400, false, pid);
        if (h == IntPtr.Zero) return true;
        CloseHandle(h);
        return false;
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
                visible.Add(new WinInfo { Hwnd = h.ToInt64(), Pid = (int)pid, Proc = proc, Title = title, Hidden = false, Elevated = elevated });
            }
            else if (includeHidden && hasCaption && !isToolWin)
            {
                hidden.Add(new WinInfo { Hwnd = h.ToInt64(), Pid = (int)pid, Proc = proc, Title = title, Hidden = true, Elevated = elevated });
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
            new() { type = INPUT_MOUSE, mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } },
            new() { type = INPUT_MOUSE, mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_LEFTDOWN | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } },
            new() { type = INPUT_MOUSE, mi = new MOUSEINPUT { dx = nx, dy = ny, dwFlags = MOUSEEVENTF_LEFTUP | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK } },
        };
        SendInput((uint)inputs.Length, inputs, Marshal.SizeOf<INPUT>());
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

            // Privacy formats blocking Win+V Clipboard History & Microsoft Cloud Clipboard Sync
            SetDwordClipboardFormat("ExcludeClipboardContentFromMonitorProcessing", 1);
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
                ["hidden"] = w.Hidden,
                ["elevated"] = w.Elevated,
            });
        }
        return new JsonObject { ["ok"] = true, ["windows"] = arr };
    }

    private static JsonObject HandleSnap(JsonObject p)
    {
        string q = p["window"]?.GetValue<string>() ?? "";
        int limit = p["limit"]?.GetValue<int>() ?? 60;
        string only = (p["only"]?.GetValue<string>() ?? "").Trim().ToLowerInvariant();
        string matchQ = (p["match"]?.GetValue<string>() ?? "").Trim().ToLowerInvariant();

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
                ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is running elevated as Administrator (Windows UIPI blocks non-elevated UIA).",
            };
        }

        var hwnd = new IntPtr(w.Hwnd);
        if (w.Hidden)
        {
            Win32.ForceForeground(hwnd);
            Thread.Sleep(150);
        }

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
                    ["ref"] = refIdx,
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
            ["title"] = w.Title,
            ["url"] = $"app://{w.Proc} (pid={w.Pid})",
            ["pid"] = w.Pid,
            ["proc"] = w.Proc,
            ["worker"] = "dotnet-uia",
            ["uia_ms"] = Math.Round(sw.Elapsed.TotalMilliseconds, 1),
            ["total_found"] = total,
            ["shown"] = items.Count,
            ["items"] = items,
        };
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

        var wins = Win32.FindWindows(true);
        var w = Win32.MatchWindow(wins, q);
        if (w == null)
        {
            return new JsonObject { ["ok"] = false, ["error"] = "Target window not found" };
        }
        if (w.Elevated)
        {
            return new JsonObject { ["ok"] = false, ["error"] = $"Target '{w.Proc}' (pid={w.Pid}) is elevated (UIPI blocked)." };
        }

        var hwnd = new IntPtr(w.Hwnd);
        Win32.ForceForeground(hwnd);
        if (w.Hidden) Thread.Sleep(150);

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
                if (hit.TryGetCurrentPattern(InvokePattern.Pattern, out object? ipObj) && ipObj is InvokePattern ip)
                {
                    ip.Invoke();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-invoke", ["window_title"] = w.Title, ["target"] = wantName };
                }
                if (hit.TryGetCurrentPattern(TogglePattern.Pattern, out object? tpObj) && tpObj is TogglePattern tp)
                {
                    tp.Toggle();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-toggle", ["window_title"] = w.Title, ["target"] = wantName };
                }
                if (hit.TryGetCurrentPattern(SelectionItemPattern.Pattern, out object? spObj) && spObj is SelectionItemPattern sp)
                {
                    sp.Select();
                    return new JsonObject { ["ok"] = true, ["method"] = "uia-select", ["window_title"] = w.Title, ["target"] = wantName };
                }
                Rect r = hit.Current.BoundingRectangle;
                Win32.ClickAt((int)(r.Left + r.Width / 2.0), (int)(r.Top + r.Height / 2.0));
                return new JsonObject { ["ok"] = true, ["method"] = "rect-click", ["window_title"] = w.Title, ["target"] = wantName };
            }
            if (cx > 0 && cy > 0)
            {
                Win32.ClickAt(cx, cy);
                return new JsonObject { ["ok"] = true, ["method"] = "cached-rect-click", ["window_title"] = w.Title, ["target"] = wantName };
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
                    hit.SetFocus();
                    SendKeys.SendWait("{ENTER}");
                }
                return new JsonObject { ["ok"] = true, ["method"] = "uia-value", ["window_title"] = w.Title, ["target"] = wantName };
            }
            hit.SetFocus();
            Thread.Sleep(60);
            SendKeys.SendWait("^a");
            SendKeys.SendWait(fillText);
            if (submit) SendKeys.SendWait("{ENTER}");
            return new JsonObject { ["ok"] = true, ["method"] = "focus-sendkeys", ["window_title"] = w.Title, ["target"] = wantName };
        }

        return new JsonObject { ["ok"] = false, ["error"] = $"Unknown interact action: {action}" };
    }

    [STAThread]
    public static int Main()
    {
        try { Win32.SetProcessDpiAwarenessContext(Win32.DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2); } catch { }
        Console.InputEncoding = Encoding.UTF8;
        Console.OutputEncoding = Encoding.UTF8;

        // Emit ready banner immediately so caller knows worker is warm
        Console.WriteLine(new JsonObject { ["ok"] = true, ["ready"] = true, ["worker"] = "dotnet-uia", ["pid"] = Environment.ProcessId }.ToJsonString(JsonOpts));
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
                    "ping" => new JsonObject { ["ok"] = true, ["worker"] = "dotnet-uia", ["pid"] = Environment.ProcessId },
                    "windows" => HandleWindows(p),
                    "snap" => HandleSnap(p),
                    "interact" => HandleInteract(p),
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
