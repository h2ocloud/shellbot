// The machine side of a live session: the picture, the front window, the mouse and the keyboard, and whether the person is using them.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace ShellBotComputer
{
    sealed class Frame { internal int Seq; internal double At; internal Rectangle Display; internal Bitmap Image; internal byte[] Thumb; }

    /// Tells the person's own mouse and keyboard from what the helper posts: every event of the helper carries `Mark`.
    static class Hands
    {
        internal static readonly IntPtr Mark = new IntPtr(0x5B07C0DE);
        static double person = -1000;
        static bool watching;
        static Native.HookProc mouse, keys;           // kept: Windows calls them
        internal static double Now { get { return Stopwatch.GetTimestamp() / (double)Stopwatch.Frequency; } }
        internal static double SincePerson { get { return Now - Volatile.Read(ref person); } }
        /// The same for a real mouse or keyboard only: remote-control software counts as the person, but so would a key that Windows' own
        /// UI Automation makes up to bring a window forward.
        internal static double SinceHand { get { return Now - Volatile.Read(ref hand); } }
        static double hand;
        static void Seen(IntPtr extra, bool madeUp)
        {
            if (extra == Mark) return;
            Volatile.Write(ref person, Now);
            if (!madeUp) Volatile.Write(ref hand, Now);
        }

        /// Low-level hooks on a thread of their own, only while a live session runs.
        internal static void Watch()
        {
            lock (typeof(Hands)) { if (watching) return; watching = true; }
            var ready = new ManualResetEvent(false);
            var t = new Thread(() =>
            {
                mouse = (code, w, l) =>
                {
                    if (code >= 0) { var e = (Native.MSLLHOOKSTRUCT)Marshal.PtrToStructure(l, typeof(Native.MSLLHOOKSTRUCT)); Seen(e.extra, (e.flags & 1) != 0); }
                    return Native.CallNextHookEx(IntPtr.Zero, code, w, l);
                };
                keys = (code, w, l) =>
                {
                    if (code >= 0) { var e = (Native.KBDLLHOOKSTRUCT)Marshal.PtrToStructure(l, typeof(Native.KBDLLHOOKSTRUCT)); Seen(e.extra, (e.flags & 0x10) != 0); }
                    return Native.CallNextHookEx(IntPtr.Zero, code, w, l);
                };
                IntPtr m = Native.GetModuleHandle(null);
                IntPtr a = Native.SetWindowsHookEx(14, mouse, m, 0), b = Native.SetWindowsHookEx(13, keys, m, 0);
                ready.Set();
                var timer = new System.Windows.Forms.Timer { Interval = 1000 };
                timer.Tick += (s, e) => { if (!Program.Broker.AnyLive) { timer.Stop(); Application.ExitThread(); } };
                timer.Start();
                Application.Run();
                Native.UnhookWindowsHookEx(a); Native.UnhookWindowsHookEx(b);
                lock (typeof(Hands)) watching = false;
            }) { IsBackground = true, Priority = ThreadPriority.Highest };
            t.SetApartmentState(ApartmentState.STA);
            t.Start();
            ready.WaitOne(1000);
        }

        static void Send(params Native.INPUT[] a) { Native.SendInput((uint)a.Length, a, Marshal.SizeOf(typeof(Native.INPUT))); }
        static Native.INPUT Mouse(uint flags, int x, int y, int data)
        { var i = new Native.INPUT { type = 0 }; i.u.mi = new Native.MOUSEINPUT { dx = x, dy = y, mouseData = data, dwFlags = flags, extra = Mark }; return i; }
        static Native.INPUT Key(ushort vk, ushort scan, uint flags)
        { var i = new Native.INPUT { type = 1 }; i.u.ki = new Native.KEYBDINPUT { vk = vk, scan = scan, dwFlags = flags, extra = Mark }; return i; }

        internal static void MoveTo(Point p)
        {
            int l = Native.GetSystemMetrics(76), t = Native.GetSystemMetrics(77), w = Native.GetSystemMetrics(78), h = Native.GetSystemMetrics(79);
            Send(Mouse(0x8000 | 0x4000 | 0x0001, (int)(((p.X - l) * 65536L + 32768) / w), (int)(((p.Y - t) * 65536L + 32768) / h), 0));
        }
        /// The pointer travels where the person can follow it. False: the person took the mouse.
        internal static bool Glide(Point to)
        {
            Native.POINT from;
            Native.GetCursorPos(out from);
            double dist = Math.Sqrt(Math.Pow(to.X - from.X, 2) + Math.Pow(to.Y - from.Y, 2)), start = Now;
            int steps = dist < 30 ? 1 : Math.Min(28, 8 + (int)(dist / 60));
            for (int i = 1; i <= steps; i++)
            {
                double f = i / (double)steps; f = f * f * (3 - 2 * f);
                MoveTo(i == steps ? to : new Point(from.X + (int)((to.X - from.X) * f), from.Y + (int)((to.Y - from.Y) * f)));
                Thread.Sleep(9);
                if (SincePerson < Now - start - 0.02) return false;
            }
            return true;
        }
        internal static void Button(bool right, bool down) { Send(Mouse(right ? (down ? 0x0008u : 0x0010u) : (down ? 0x0002u : 0x0004u), 0, 0, 0)); }
        internal static void Wheel(int dy, int dx)
        {
            for (int left = Math.Abs(dy); left > 0; left--) { Send(Mouse(0x0800, 0, 0, dy > 0 ? -40 : 40)); Thread.Sleep(4); }
            for (int left = Math.Abs(dx); left > 0; left--) { Send(Mouse(0x1000, 0, 0, dx > 0 ? 40 : -40)); Thread.Sleep(4); }
        }

        static bool Extended(ushort vk) { return (vk >= 0x21 && vk <= 0x28) || vk == 0x2D || vk == 0x2E || vk == 0x5B || vk == 0x5D; }
        static Native.INPUT Press(ushort vk, bool down)
        { return Key(vk, (ushort)Native.MapVirtualKey(vk, 0), (Extended(vk) ? 1u : 0u) | (down ? 0u : 2u)); }
        internal static void Chord(Combo k)
        {
            var mods = new List<ushort>();
            if (k.Ctrl) mods.Add(0x11); if (k.Alt) mods.Add(0x12); if (k.Shift) mods.Add(0x10); if (k.Win) mods.Add(0x5B);
            var a = mods.Select(m => Press(m, true)).ToList();
            a.Add(Press(k.Vk, true)); a.Add(Press(k.Vk, false));
            mods.Reverse();
            a.AddRange(mods.Select(m => Press(m, false)));
            Send(a.ToArray());
        }
        /// One character as itself, whatever the keyboard layout. `past`: the window from PastInputMethod, or zero.
        internal static void Character(char c, IntPtr past)
        {
            if (c == '\n' || c == '\t')
            {
                ushort vk = c == '\n' ? (ushort)0x0D : (ushort)0x09;
                if (past != IntPtr.Zero) Thread.Sleep(40);             // what was posted goes in first, and the key before what is posted next
                Send(Press(vk, true), Press(vk, false));
                if (past != IntPtr.Zero) Thread.Sleep(40);
            }
            else if (past != IntPtr.Zero) Native.PostMessage(past, 0x0102, new IntPtr(c), new IntPtr(1));                 // WM_CHAR
            else Send(Key(0, c, 4), Key(0, c, 4 | 2));
        }
        /// Where characters go when a Chinese, Japanese or Korean input method is on in the front window: it would hold a character sent as
        /// a key back in its composition, and the field would not get it (measured with Microsoft Bopomofo), so they go to the window that has
        /// the focus. Zero: send keys (another layout, or a window kind that does not take characters this way).
        internal static IntPtr PastInputMethod()
        {
            int pid, thread = Native.GetWindowThreadProcessId(Native.GetForegroundWindow(), out pid);
            var g = new Native.GUITHREADINFO { size = Marshal.SizeOf(typeof(Native.GUITHREADINFO)) };
            if (!Rules.HasInputMethod(Native.GetKeyboardLayout(thread).ToInt64()) || !Native.GetGUIThreadInfo(thread, ref g) || g.focus == IntPtr.Zero) return IntPtr.Zero;
            return Native.ClassOf(g.focus).StartsWith("Windows.UI.", StringComparison.Ordinal) ? IntPtr.Zero : g.focus;
        }
        internal static bool ModifierHeld { get { return new[] { 0x10, 0x11, 0x12, 0x5B, 0x5C }.Any(v => (Native.GetAsyncKeyState(v) & 0x8000) != 0); } }
    }

    static class Machine
    {
        static int seq;
        static readonly object gate = new object();
        static readonly Queue<Bitmap> kept = new Queue<Bitmap>();
        static Frame latest;
        internal static Frame Latest { get { return latest; } }

        // -- the picture ----------------------------------------------------------------------------------------
        static Bitmap Grab(Rectangle d)
        {
            var b = new Bitmap(d.Width, d.Height, PixelFormat.Format24bppRgb);
            IntPtr screen = Native.GetDC(IntPtr.Zero);
            bool ok = false;
            using (var g = Graphics.FromImage(b))
            {
                IntPtr to = g.GetHdc();
                ok = screen != IntPtr.Zero && Native.BitBlt(to, 0, 0, d.Width, d.Height, screen, d.Left, d.Top, 0x40CC0020);        // SRCCOPY | CAPTUREBLT
                g.ReleaseHdc(to);
            }
            if (screen != IntPtr.Zero) Native.ReleaseDC(IntPtr.Zero, screen);
            if (ok) return b;
            b.Dispose(); return null;                                  // locked, or a Windows security question: nothing to see
        }
        static byte[] Small(Bitmap b)
        {
            using (var s = new Bitmap(96, 54, PixelFormat.Format24bppRgb))
            {
                using (var g = Graphics.FromImage(s)) { g.InterpolationMode = InterpolationMode.HighQualityBilinear; g.DrawImage(b, 0, 0, 96, 54); }
                var bits = s.LockBits(new Rectangle(0, 0, 96, 54), ImageLockMode.ReadOnly, PixelFormat.Format24bppRgb);
                var raw = new byte[bits.Stride * 54]; Marshal.Copy(bits.Scan0, raw, 0, raw.Length); s.UnlockBits(bits);
                var grey = new byte[96 * 54];
                for (int y = 0; y < 54; y++) for (int x = 0; x < 96; x++) { int i = y * bits.Stride + x * 3; grey[y * 96 + x] = (byte)((raw[i] * 29 + raw[i + 1] * 150 + raw[i + 2] * 77) >> 8); }
                return grey;
            }
        }
        internal static byte[] Thumb(Rectangle d) { using (var b = Grab(d)) return b == null ? null : Small(b); }

        internal static Frame Capture(Rectangle d)
        {
            var b = Grab(d);
            if (b == null) return null;
            lock (gate)
            {
                kept.Enqueue(b);
                while (kept.Count > 6) kept.Dequeue().Dispose();
                return latest = new Frame { Seq = ++seq, At = Hands.Now, Display = d, Image = b, Thumb = Small(b) };
            }
        }

        static readonly ImageCodecInfo jpeg = ImageCodecInfo.GetImageEncoders().First(c => c.MimeType == "image/jpeg");
        /// The frame as a JPEG no longer than `edge`, small enough for one reply.
        internal static byte[] Jpeg(Frame f, int edge, out int w, out int h)
        {
            double k = Math.Min(1.0, edge / (double)Math.Max(f.Display.Width, f.Display.Height));
            w = Math.Max(1, (int)Math.Round(f.Display.Width * k)); h = Math.Max(1, (int)Math.Round(f.Display.Height * k));
            using (var s = new Bitmap(w, h, PixelFormat.Format24bppRgb))
            {
                lock (gate) using (var g = Graphics.FromImage(s)) { g.InterpolationMode = InterpolationMode.HighQualityBicubic; g.PixelOffsetMode = PixelOffsetMode.HighQuality; g.DrawImage(f.Image, new Rectangle(0, 0, w, h)); }
                foreach (long q in new long[] { 75, 55, 35, 20 })
                    using (var m = new MemoryStream())
                    {
                        var p = new EncoderParameters(1); p.Param[0] = new EncoderParameter(Encoder.Quality, q);
                        s.Save(m, jpeg, p);
                        if (m.Length < 600000 || q == 20) return m.ToArray();
                    }
            }
            return null;
        }
        /// The part of the frame around a point (the whole frame without one), for the approval window.
        internal static Bitmap Crop(Frame f, Point? p, Size size)
        {
            var part = f.Display;
            if (p.HasValue) { part = new Rectangle(p.Value.X - size.Width / 2, p.Value.Y - size.Height / 2, size.Width, size.Height); part.X = Math.Max(f.Display.Left, Math.Min(part.X, f.Display.Right - part.Width)); part.Y = Math.Max(f.Display.Top, Math.Min(part.Y, f.Display.Bottom - part.Height)); }
            var o = new Bitmap(size.Width, size.Height, PixelFormat.Format24bppRgb);
            lock (gate) using (var g = Graphics.FromImage(o))
            {
                g.InterpolationMode = InterpolationMode.HighQualityBicubic;
                var src = part; src.Offset(-f.Display.Left, -f.Display.Top);
                if (p.HasValue) g.DrawImage(f.Image, new Rectangle(Point.Empty, size), src, GraphicsUnit.Pixel);
                else { double k = Math.Min(size.Width / (double)part.Width, size.Height / (double)part.Height); g.Clear(Color.Black); g.DrawImage(f.Image, new Rectangle(0, 0, (int)(part.Width * k), (int)(part.Height * k))); }
                if (p.HasValue) using (var pen = new Pen(Color.FromArgb(230, 40, 40), 3)) { int x = p.Value.X - part.X, y = p.Value.Y - part.Y; g.DrawEllipse(pen, x - 16, y - 16, 32, 32); }
            }
            return o;
        }

        // -- windows ------------------------------------------------------------------------------------------------
        /// The window the person works in; the helper's own windows do not count.
        internal static IntPtr FrontWindow()
        {
            IntPtr h = Native.GetForegroundWindow();
            if (h != IntPtr.Zero && Native.PidOf(h) != Program.Pid) return Native.GetAncestor(h, Native.GA_ROOT);
            var next = Apps.Windows().FirstOrDefault(a => !Native.IsIconic(a.Window));
            return next == null ? IntPtr.Zero : next.Window;
        }
        internal static AppInfo FrontApp()
        {
            IntPtr h = FrontWindow();
            string id = Apps.IdOfWindow(h);
            if (id.Length == 0) return null;
            int pid = Apps.PidOfWindow(h);
            return new AppInfo { Id = id, Pid = pid, Window = h, Name = id == Apps.ShellBot ? "ShellBot" : Apps.NameOf(id) ?? Apps.NameOfPid(pid), Active = true };
        }
        /// The desktop and the taskbar are not a window keys may go to: Delete there removes what is selected.
        internal static bool IsDesktop(IntPtr h) { string c = Native.ClassOf(h); return c == "Progman" || c == "WorkerW" || c == "Shell_TrayWnd" || c == "Shell_SecondaryTrayWnd"; }

        internal static Rectangle[] Displays() { return Screen.AllScreens.Select(s => s.Bounds).ToArray(); }
        /// The screen that holds most of the front window, else the main one.
        internal static Rectangle FrontDisplay()
        {
            IntPtr h = FrontWindow();
            if (h != IntPtr.Zero && !IsDesktop(h))
            {
                var b = Native.Bounds(h);
                var best = Displays().Select(d => new { d, i = Rectangle.Intersect(d, b) }).OrderByDescending(x => (long)x.i.Width * x.i.Height).First();
                if (best.i.Width > 0 && best.i.Height > 0) return best.d;
            }
            return Screen.PrimaryScreen.Bounds;
        }
        /// The front window and what belongs to it on top of it (menus, drop-downs), the topmost first.
        internal static List<IntPtr> FrontStack(IntPtr front)
        {
            var list = new List<IntPtr>();
            int pid = Native.PidOf(front);
            Native.EnumWindows((h, l) =>
            {
                if (h == front) { list.Add(h); return false; }
                if (Native.PidOf(h) == pid && Native.IsWindowVisible(h) && !Native.Cloaked(h) && (Native.GetWindowLong(h, Native.GWL_EXSTYLE) & Native.WS_EX_TRANSPARENT) == 0)
                { var b = Native.Bounds(h); if (b.Width > 8 && b.Height > 8) list.Add(h); }
                return true;
            }, IntPtr.Zero);
            if (!list.Contains(front)) { list.Clear(); list.Add(front); }
            return list;
        }

        /// The window a click at `p` reaches, the helper's own left out.
        internal static IntPtr WindowAt(Point p)
        {
            IntPtr h = Native.GetAncestor(Native.WindowFromPoint(new Native.POINT(p.X, p.Y)), Native.GA_ROOT);
            if (h != IntPtr.Zero && Native.PidOf(h) != Program.Pid) return h;
            IntPtr found = IntPtr.Zero;
            Native.EnumWindows((w, l) =>
            {
                if (Native.IsWindowVisible(w) && !Native.Cloaked(w) && Native.PidOf(w) != Program.Pid && Native.Bounds(w).Contains(p)
                    && (Native.GetWindowLong(w, Native.GWL_EXSTYLE) & Native.WS_EX_TRANSPARENT) == 0) { found = w; return false; }
                return true;
            }, IntPtr.Zero);
            return found;
        }

        internal static Hit HitTest(Point p)
        {
            IntPtr w = WindowAt(p);
            if (w == IntPtr.Zero) return null;
            string app = Apps.IdOfWindow(w);
            Func<Hit> read = () =>
            {
                var x = Uia.At(p);
                // another program's answer (an overlay, the helper's own window): the window under the point still says whose step it is
                if (x == null || x.Pid == Program.Pid) x = new Hit { Unread = true };
                x.App = app;
                if (x.Pid == 0 || x.Pid == Program.Pid) x.Pid = Apps.PidOfWindow(w);
                return x;
            };
            var h = read();
            if (Apps.Kind(app) == Category.Browser)
            {
                // Chromium answers from what it last knew there and looks it up afterwards: an answer counts once it came three times in a row
                int same = 0;
                for (int i = 0; i < 8 && same < 2; i++) { Thread.Sleep(40); var n = read(); same = n.Same(h) ? same + 1 : 0; h = n; }
                if (same < 2) h.Unread = true;
                if (Rules.Continues(h.Role, h.Title)) h.Consent = Rules.IsConsentPage(Uia.PageAddress(p, null));
            }
            return h;
        }
        internal static Hit Focused(string app) { var h = Uia.Focused(); if (h != null) h.App = app; return h; }

        /// A window's close button, also where the program draws it itself and gives it no name.
        internal static bool Closes(Hit h, Point? p)
        {
            if (h != null && h.CloseButton) return true;
            if (!p.HasValue || (h != null && Rules.IsName(h.Title) && Rules.Pressable.Contains(h.Role))) return false;
            IntPtr w = WindowAt(p.Value);
            if (w == IntPtr.Zero || (Native.GetWindowLong(w, Native.GWL_STYLE) & 0x00C80000) == 0) return false;     // no caption, no system menu
            var b = Native.Bounds(w);
            int c = (int)(48 * Native.ScaleAt(p.Value));
            return p.Value.X >= b.Right - c && p.Value.X <= b.Right && p.Value.Y >= b.Top && p.Value.Y <= b.Top + c * 3 / 4;
        }

        /// Waits until the screen has not changed for a quarter of a second, one second at most.
        internal static void Settle(Rectangle d)
        {
            double start = Hands.Now, still = start;
            var last = Thumb(d);
            while (Hands.Now - start < 1.0 && Hands.Now - still < 0.25)
            {
                Thread.Sleep(50);
                var t = Thumb(d);
                if (Rules.Changed(last, t)) still = Hands.Now;
                last = t;
            }
        }

        /// After a background step: an app that came forward because of it goes back behind the window the person had in front, unless the
        /// person used the mouse or the keyboard meanwhile (then it may be their doing).
        internal static void KeepFront(IntPtr front, int pid, double since)
        {
            if (front == IntPtr.Zero || Native.PidOf(front) == pid) return;
            double until = Hands.Now + 0.3;                            // from the end of the step: a slow one took its time already
            while (Hands.Now < until && Hands.SinceHand > Hands.Now - since)
            {
                IntPtr now = Native.GetForegroundWindow();
                if (now != front && now != IntPtr.Zero && Native.PidOf(now) == pid) Raise(front);
                Thread.Sleep(20);
            }
        }

        // -- opening -------------------------------------------------------------------------------------------------
        internal static bool Raise(IntPtr h)
        {
            if (Native.IsIconic(h)) Native.ShowWindow(h, 9);
            for (int i = 0; i < 3; i++)
            {
                if (Native.GetForegroundWindow() == h) return true;
                // Windows lets a program change the front window only when it had the last input: lend it the front window's
                int other, me = Native.GetCurrentThreadId(), front = Native.GetWindowThreadProcessId(Native.GetForegroundWindow(), out other);
                bool joined = front != 0 && front != me && Native.AttachThreadInput(me, front, true);
                Native.BringWindowToTop(h);
                Native.SetForegroundWindow(h);
                if (joined) Native.AttachThreadInput(me, front, false);
                Thread.Sleep(120);
            }
            return Native.GetForegroundWindow() == h;
        }
        /// Null: opened, or already there and brought forward.
        internal static string Open(string id)
        {
            var w = Apps.Windows().FirstOrDefault(a => a.Id == id);
            if (w != null) { Raise(w.Window); return null; }
            string file = Apps.Locate(id);
            if (file == null) return "app_not_found";
            try { using (Process.Start(new ProcessStartInfo(file) { UseShellExecute = true, WorkingDirectory = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile) })) { } }
            catch (Exception) { return "failed"; }
            return null;
        }
    }
}
