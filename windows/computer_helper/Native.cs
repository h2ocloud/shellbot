// The Win32 calls the helper needs. Nothing here decides anything.
using System;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text;

namespace ShellBotComputer
{
    static class Native
    {
        [StructLayout(LayoutKind.Sequential)]
        internal struct RECT { public int Left, Top, Right, Bottom; internal Rectangle ToRectangle() { return Rectangle.FromLTRB(Left, Top, Right, Bottom); } }
        [StructLayout(LayoutKind.Sequential)]
        internal struct POINT { public int X, Y; internal POINT(int x, int y) { X = x; Y = y; } }

        // -- windows ----------------------------------------------------------
        internal delegate bool EnumProc(IntPtr h, IntPtr l);
        [DllImport("user32.dll")] internal static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] internal static extern bool SetForegroundWindow(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool BringWindowToTop(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool ShowWindow(IntPtr h, int cmd);
        [DllImport("user32.dll")] internal static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool IsWindow(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] internal static extern bool EnumWindows(EnumProc p, IntPtr l);
        [DllImport("user32.dll")] internal static extern bool EnumChildWindows(IntPtr h, EnumProc p, IntPtr l);
        [DllImport("user32.dll")] internal static extern int GetWindowThreadProcessId(IntPtr h, out int pid);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern int GetClassName(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
        [DllImport("user32.dll")] internal static extern bool GetWindowRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] internal static extern IntPtr GetAncestor(IntPtr h, uint flags);
        [DllImport("user32.dll")] internal static extern IntPtr GetWindow(IntPtr h, uint cmd);
        [DllImport("user32.dll")] internal static extern IntPtr WindowFromPoint(POINT p);
        [DllImport("user32.dll")] internal static extern int GetWindowLong(IntPtr h, int i);
        [DllImport("user32.dll")] internal static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int hh, uint flags);
        [DllImport("user32.dll")] internal static extern bool SetWindowDisplayAffinity(IntPtr h, uint a);
        [DllImport("user32.dll")] internal static extern bool AttachThreadInput(int a, int b, bool on);
        [DllImport("kernel32.dll")] internal static extern int GetCurrentThreadId();
        [DllImport("dwmapi.dll")] internal static extern int DwmGetWindowAttribute(IntPtr h, int attr, out RECT r, int size);
        [DllImport("dwmapi.dll")] internal static extern int DwmGetWindowAttribute(IntPtr h, int attr, out int v, int size);
        internal const int GWL_STYLE = -16, GWL_EXSTYLE = -20;
        internal const int WS_EX_TRANSPARENT = 0x20, WS_EX_TOOLWINDOW = 0x80, WS_EX_LAYERED = 0x80000, WS_EX_NOACTIVATE = 0x8000000, WS_EX_TOPMOST = 8;
        internal const uint GA_ROOT = 2, GA_ROOTOWNER = 3, GW_OWNER = 4;
        internal const uint WDA_EXCLUDEFROMCAPTURE = 0x11;

        internal static string ClassOf(IntPtr h) { var s = new StringBuilder(256); GetClassName(h, s, s.Capacity); return s.ToString(); }
        internal static string TitleOf(IntPtr h) { var s = new StringBuilder(512); GetWindowText(h, s, s.Capacity); return s.ToString(); }
        [StructLayout(LayoutKind.Sequential)] internal struct GUITHREADINFO { public int size, flags; public IntPtr active, focus, capture, menu, move, caret; public RECT rc; }
        [DllImport("user32.dll")] internal static extern bool GetGUIThreadInfo(int thread, ref GUITHREADINFO g);
        [DllImport("user32.dll")] internal static extern IntPtr GetKeyboardLayout(int thread);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern IntPtr SendMessageTimeout(IntPtr h, uint m, IntPtr w, IntPtr l, uint flags, uint ms, out IntPtr r);
        [DllImport("user32.dll", CharSet = CharSet.Unicode)] internal static extern IntPtr SendMessageTimeout(IntPtr h, uint m, IntPtr w, string l, uint flags, uint ms, out IntPtr r);
        [StructLayout(LayoutKind.Sequential)] internal struct MSG { public IntPtr hwnd; public uint message; public IntPtr wParam, lParam; public uint time; public int x, y; }
        [DllImport("user32.dll")] internal static extern int GetMessage(out MSG m, IntPtr h, uint first, uint last);
        internal static int PidOf(IntPtr h) { int p; GetWindowThreadProcessId(h, out p); return p; }
        internal static bool Cloaked(IntPtr h) { int v; return DwmGetWindowAttribute(h, 14, out v, 4) == 0 && v != 0; }
        /// The window as it is seen (without the invisible resize border).
        internal static Rectangle Bounds(IntPtr h)
        {
            RECT r;
            if (DwmGetWindowAttribute(h, 9, out r, Marshal.SizeOf(typeof(RECT))) == 0 && r.Right > r.Left) return r.ToRectangle();
            return GetWindowRect(h, out r) ? r.ToRectangle() : Rectangle.Empty;
        }

        // -- input ------------------------------------------------------------
        [StructLayout(LayoutKind.Sequential)]
        internal struct MOUSEINPUT { public int dx, dy; public int mouseData; public uint dwFlags, time; public IntPtr extra; }
        [StructLayout(LayoutKind.Sequential)]
        internal struct KEYBDINPUT { public ushort vk, scan; public uint dwFlags, time; public IntPtr extra; }
        [StructLayout(LayoutKind.Explicit)]
        internal struct INPUTUNION { [FieldOffset(0)] public MOUSEINPUT mi; [FieldOffset(0)] public KEYBDINPUT ki; }
        [StructLayout(LayoutKind.Sequential)]
        internal struct INPUT { public uint type; public INPUTUNION u; }
        [DllImport("user32.dll", SetLastError = true)] internal static extern uint SendInput(uint n, INPUT[] a, int size);
        [DllImport("user32.dll")] internal static extern int GetSystemMetrics(int i);
        [DllImport("user32.dll")] internal static extern bool GetCursorPos(out POINT p);
        [DllImport("user32.dll")] internal static extern uint MapVirtualKey(uint c, uint t);
        [DllImport("user32.dll")] internal static extern short GetAsyncKeyState(int vk);
        [DllImport("user32.dll")] internal static extern bool RegisterHotKey(IntPtr h, int id, uint mods, uint vk);
        [DllImport("user32.dll")] internal static extern bool UnregisterHotKey(IntPtr h, int id);

        internal delegate IntPtr HookProc(int code, IntPtr w, IntPtr l);
        [StructLayout(LayoutKind.Sequential)] internal struct MSLLHOOKSTRUCT { public POINT pt; public uint mouseData, flags, time; public IntPtr extra; }
        [StructLayout(LayoutKind.Sequential)] internal struct KBDLLHOOKSTRUCT { public uint vk, scan, flags, time; public IntPtr extra; }
        [DllImport("user32.dll", SetLastError = true)] internal static extern IntPtr SetWindowsHookEx(int id, HookProc p, IntPtr mod, uint thread);
        [DllImport("user32.dll")] internal static extern bool UnhookWindowsHookEx(IntPtr h);
        [DllImport("user32.dll")] internal static extern IntPtr CallNextHookEx(IntPtr h, int code, IntPtr w, IntPtr l);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] internal static extern IntPtr GetModuleHandle(string n);

        [StructLayout(LayoutKind.Sequential)] internal struct INPUT_MESSAGE_SOURCE { public int deviceType, originId; }
        [DllImport("user32.dll")] internal static extern bool GetCurrentInputMessageSource(out INPUT_MESSAGE_SOURCE s);
        /// The message being handled comes from a real mouse or keyboard, not from a program.
        internal static bool FromHardware() { INPUT_MESSAGE_SOURCE s; return GetCurrentInputMessageSource(out s) && s.originId == 1; }

        // -- drawing ----------------------------------------------------------
        [DllImport("user32.dll")] internal static extern IntPtr GetDC(IntPtr h);
        [DllImport("user32.dll")] internal static extern int ReleaseDC(IntPtr h, IntPtr dc);
        [DllImport("gdi32.dll", SetLastError = true)] internal static extern bool BitBlt(IntPtr to, int x, int y, int w, int h, IntPtr from, int sx, int sy, uint op);
        [DllImport("user32.dll")] internal static extern bool SetProcessDpiAwarenessContext(IntPtr v);
        [DllImport("shcore.dll")] internal static extern int GetDpiForMonitor(IntPtr mon, int type, out uint x, out uint y);
        [DllImport("user32.dll")] internal static extern IntPtr MonitorFromPoint(POINT p, uint flags);
        internal static float ScaleAt(Point p)
        {
            uint x, y;
            try { if (GetDpiForMonitor(MonitorFromPoint(new POINT(p.X, p.Y), 2), 0, out x, out y) == 0) return x / 96f; } catch (Exception) { }
            return 1f;
        }

        // -- processes ----------------------------------------------------------
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        internal struct PROCESSENTRY32 { public uint size, usage, pid; public IntPtr heap; public uint module, threads, parent; public int pri; public uint flags; [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 260)] public string exe; }
        [DllImport("kernel32.dll", SetLastError = true)] internal static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint pid);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, EntryPoint = "Process32FirstW")] internal static extern bool Process32First(IntPtr s, ref PROCESSENTRY32 e);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, EntryPoint = "Process32NextW")] internal static extern bool Process32Next(IntPtr s, ref PROCESSENTRY32 e);
        [DllImport("kernel32.dll", SetLastError = true)] internal static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
        [DllImport("kernel32.dll")] internal static extern bool CloseHandle(IntPtr h);
        [DllImport("kernel32.dll")] internal static extern uint WaitForSingleObject(IntPtr h, uint ms);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] internal static extern bool QueryFullProcessImageName(IntPtr h, uint f, StringBuilder s, ref int n);
        [DllImport("kernel32.dll")] internal static extern bool GetProcessTimes(IntPtr h, out long c, out long e, out long k, out long u);
        [DllImport("ntdll.dll")] internal static extern int NtQueryInformationProcess(IntPtr h, int cls, IntPtr buf, int len, out int ret);
        [DllImport("advapi32.dll", SetLastError = true)] internal static extern bool OpenProcessToken(IntPtr p, uint access, out IntPtr t);
        [DllImport("advapi32.dll")] internal static extern bool GetTokenInformation(IntPtr t, int cls, IntPtr buf, int len, out int ret);
        [DllImport("advapi32.dll")] internal static extern IntPtr GetSidSubAuthority(IntPtr sid, uint i);
        [DllImport("advapi32.dll")] internal static extern IntPtr GetSidSubAuthorityCount(IntPtr sid);
        [DllImport("kernel32.dll", SetLastError = true)] internal static extern bool GetNamedPipeClientProcessId(Microsoft.Win32.SafeHandles.SafePipeHandle p, out uint pid);
        internal const uint QUERY_LIMITED = 0x1000, SYNCHRONIZE = 0x100000;

        // -- signatures ---------------------------------------------------------
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        internal struct WINTRUST_FILE_INFO { public uint size; public string path; public IntPtr file; public IntPtr subject; }
        [StructLayout(LayoutKind.Sequential)]
        internal struct WINTRUST_DATA { public uint size; public IntPtr policy, sip; public uint ui, revocation, choice; public IntPtr info; public uint state; public IntPtr stateData; public IntPtr url; public uint provFlags, uiContext; public IntPtr sigSettings; }
        [DllImport("wintrust.dll", CharSet = CharSet.Unicode)] internal static extern int WinVerifyTrust(IntPtr w, ref Guid action, ref WINTRUST_DATA d);
    }
}
