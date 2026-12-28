// The helper's own windows: the request, one step, the hand-over, the banner with Stop, the frame and the glow.
// They never take the focus and are left out of every picture an AI gets. Allow, and every box, takes a real mouse click only:
// a click or a message made by a program is ignored, and so is one while another window covers the button.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;

namespace ShellBotComputer
{
    static class Look
    {
        internal static readonly Color Back = Color.FromArgb(32, 33, 36), Fore = Color.FromArgb(236, 236, 236), Dim = Color.FromArgb(170, 172, 178), Warn = Color.FromArgb(255, 138, 128), Accent = Color.FromArgb(76, 141, 255), Red = Color.FromArgb(178, 38, 44);
        internal static Font Font(float px, bool bold = false) { return new Font(Texts.Chinese ? "Microsoft JhengHei UI" : "Segoe UI", px, bold ? FontStyle.Bold : FontStyle.Regular, GraphicsUnit.Pixel); }
    }

    /// A button or a check box that a program cannot press.
    sealed class HandControl : Control
    {
        internal bool Box, Checked, Main, NeedsHand = true;
        internal Func<bool> Ready = () => true;
        internal event Action Pressed;
        bool down;
        internal HandControl() { SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw, true); Cursor = Cursors.Hand; TabStop = false; }
        protected override void WndProc(ref Message m)
        {
            if (m.Msg == 0x201 || m.Msg == 0x203) { down = Enabled && Ready() && (!NeedsHand || Native.FromHardware()); }
            else if (m.Msg == 0x202 && down)
            {
                down = false;
                var p = new Point((short)(long)m.LParam, (short)((long)m.LParam >> 16));
                if (Enabled && Ready() && ClientRectangle.Contains(p) && (!NeedsHand || Native.FromHardware())) { if (Box) { Checked = !Checked; Invalidate(); } if (Pressed != null) Pressed(); }
                if (IsDisposed) return;                                // the press closed the window
            }
            base.WndProc(ref m);
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics; g.SmoothingMode = SmoothingMode.AntiAlias;
            bool on = Enabled && Ready();
            float k = Font.Size / 14f;
            if (!Box)
            {
                g.Clear(Parent.BackColor);
                using (var b = new SolidBrush(!on ? Color.FromArgb(70, 72, 78) : Main ? Look.Accent : Color.FromArgb(74, 77, 84))) g.FillRectangle(b, ClientRectangle);
                TextRenderer.DrawText(g, Text, Font, ClientRectangle, on ? Color.White : Look.Dim, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.EndEllipsis);
                return;
            }
            g.Clear(Parent.BackColor);
            var box = new RectangleF(1, 2 * k, 16 * k, 16 * k);
            using (var b = new SolidBrush(Checked ? Look.Accent : Color.FromArgb(58, 60, 66))) g.FillRectangle(b, box);
            using (var p = new Pen(Checked ? Look.Accent : Look.Dim, 1.2f * k)) g.DrawRectangle(p, box.X, box.Y, box.Width, box.Height);
            if (Checked) using (var p = new Pen(Color.White, 2 * k)) g.DrawLines(p, new[] { new PointF(5 * k, 10 * k), new PointF(8 * k, 14 * k), new PointF(14 * k, 6 * k) });
            TextRenderer.DrawText(g, Text, Font, new Rectangle((int)(24 * k), 0, Width - (int)(24 * k), Height), Enabled ? Look.Fore : Look.Dim, TextFormatFlags.WordBreak | TextFormatFlags.Left);
        }
        internal int Fit(int width) { return TextRenderer.MeasureText(Text, Font, new Size(width - (int)(24 * Font.Size / 14f), 0), TextFormatFlags.WordBreak).Height + 4; }
    }

    abstract class Quiet : Form
    {
        protected Quiet() { ShowInTaskbar = false; TopMost = true; StartPosition = FormStartPosition.Manual; AutoScaleMode = AutoScaleMode.None; BackColor = Look.Back; ForeColor = Look.Fore; }
        protected override bool ShowWithoutActivation { get { return true; } }
        protected virtual int Extra { get { return Native.WS_EX_NOACTIVATE | Native.WS_EX_TOOLWINDOW | Native.WS_EX_TOPMOST; } }
        protected override CreateParams CreateParams { get { var c = base.CreateParams; c.ExStyle |= Extra; return c; } }
        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
#if TESTBUILD
            if (TestBuild.Show) return;
#endif
            Native.SetWindowDisplayAffinity(Handle, Native.WDA_EXCLUDEFROMCAPTURE);
        }
        protected override void WndProc(ref Message m) { if (m.Msg == 0x21) { m.Result = new IntPtr(3); return; } base.WndProc(ref m); }     // a click does not take the focus
    }

    /// A window that waits for the person.
    sealed class Panel : Quiet
    {
        readonly FlowLayoutPanel body = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, WrapContents = false, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink };
        readonly List<HandControl> guarded = new List<HandControl>();
        readonly Timer timer = new Timer { Interval = 100 };
        readonly float k; readonly int width; readonly Label note;
        DateTime clearSince = DateTime.UtcNow; bool clear; internal DateTime? Until; internal Action Unanswered;

        internal Panel(string title, int logical)
        {
            var screen = Screen.FromPoint(Cursor.Position);
            k = Native.ScaleAt(Cursor.Position); width = (int)(logical * k);
            FormBorderStyle = FormBorderStyle.None; Padding = new Padding((int)(18 * k)); Controls.Add(body); body.Location = new Point(Padding.Left, Padding.Top);
            Add(title, 17, Look.Fore, true, 6);
            note = new Label { Text = Texts.Get.Covered, ForeColor = Look.Warn, Font = Look.Font(13 * k), AutoSize = true, Visible = false };
            timer.Tick += (s, e) => Check();
            FormClosed += (s, e) => timer.Dispose();
            Tag = screen;
        }
        protected override void OnPaint(PaintEventArgs e) { base.OnPaint(e); using (var p = new Pen(Look.Accent, 2 * k)) e.Graphics.DrawRectangle(p, k, k, Width - 2 * k, Height - 2 * k); }

        internal void Add(string text, float size = 14, Color? color = null, bool bold = false, int gap = 4)
        { body.Controls.Add(new Label { Text = text, UseMnemonic = false, Font = Look.Font(size * k, bold), ForeColor = color ?? Look.Fore, AutoSize = true, MaximumSize = new Size(width, 0), Margin = new Padding(0, 0, 0, (int)(gap * k)) }); }
        internal void Add(Image picture)
        { body.Controls.Add(new PictureBox { Image = picture, SizeMode = PictureBoxSizeMode.Zoom, Width = width, Height = width * picture.Height / picture.Width, Margin = new Padding(0, (int)(4 * k), 0, (int)(8 * k)) }); }
        internal HandControl Check(string text, bool on, Action changed)
        {
            var c = new HandControl { Box = true, Checked = on, Text = text, Font = Look.Font(14 * k), Width = width, Margin = new Padding(0, (int)(6 * k), 0, 0) };
            c.Height = c.Fit(width); c.Ready = () => clear; c.Pressed += changed;
            guarded.Add(c); body.Controls.Add(c);
            return c;
        }
        internal FlowLayoutPanel Row() { var f = new FlowLayoutPanel { AutoSize = true, Margin = new Padding((int)(24 * k), (int)(4 * k), 0, 0), WrapContents = false }; body.Controls.Add(f); return f; }
        internal HandControl Button(Control row, string text, bool main, bool guard, int w, Action pressed)
        {
            var b = new HandControl { Text = text, Main = main, Font = Look.Font(14 * k, main), Width = (int)(w * k), Height = (int)(34 * k), Margin = new Padding(0, 0, (int)(8 * k), 0), NeedsHand = guard };
            if (guard) { b.Ready = () => clear; guarded.Add(b); }
            b.Pressed += pressed; row.Controls.Add(b);
            return b;
        }
        internal void Open()
        {
            body.Controls.Add(note);
            var area = ((Screen)Tag).WorkingArea;
            ClientSize = new Size(body.PreferredSize.Width + Padding.Horizontal, Math.Min(body.PreferredSize.Height + Padding.Vertical, area.Height));
            Location = new Point(area.Left + (area.Width - Width) / 2, area.Top + Math.Max(0, (area.Height - Height) / 3));
            Show(); timer.Start();
        }
        /// Allow works once nothing has covered this window for a second.
        void Check()
        {
            var spots = guarded.Where(c => c.Visible).SelectMany(c => { var r = c.RectangleToScreen(c.ClientRectangle); return new[] { new Point(r.Left + 3, r.Top + 3), new Point(r.Left + r.Width / 2, r.Top + r.Height / 2), new Point(r.Right - 4, r.Bottom - 4) }; })
                .Concat(new[] { new Point(Left + 6, Top + 6), new Point(Right - 7, Top + 6), new Point(Left + 6, Bottom - 7), new Point(Right - 7, Bottom - 7) });
            bool covered = spots.Any(p => Native.GetAncestor(Native.WindowFromPoint(new Native.POINT(p.X, p.Y)), Native.GA_ROOT) != Handle);
            if (covered) clearSince = DateTime.UtcNow;
            bool now = (DateTime.UtcNow - clearSince).TotalSeconds >= 1;
            if (note.Visible != covered) { note.Visible = covered; ClientSize = new Size(ClientSize.Width, body.PreferredSize.Height + Padding.Vertical); }
            if (now != clear) { clear = now; foreach (var c in guarded) c.Invalidate(); }
            if (covered) Native.SetWindowPos(Handle, new IntPtr(-1), 0, 0, 0, 0, 0x13);
            if (Until.HasValue && DateTime.UtcNow >= Until.Value) { Until = null; Unanswered(); }
        }
    }

    /// Windows a click goes through: the frame along the screen's edges, the ring around the pointer.
    sealed class Overlay : Quiet
    {
        internal Overlay(Color c, double opacity) { FormBorderStyle = FormBorderStyle.None; BackColor = c; Opacity = opacity; }
        protected override int Extra { get { return base.Extra | Native.WS_EX_TRANSPARENT | Native.WS_EX_LAYERED; } }
        internal void Ring(Point p, int r, int thick)
        {
            var path = new GraphicsPath(); path.AddEllipse(0, 0, 2 * r, 2 * r); path.AddEllipse(thick, thick, 2 * (r - thick), 2 * (r - thick));
            var old = Region; Region = new Region(path); if (old != null) old.Dispose(); path.Dispose();
            Bounds = new Rectangle(p.X - r, p.Y - r, 2 * r, 2 * r);
        }
    }

    sealed class Banner : Quiet
    {
        internal readonly Label Text1 = new Label { AutoSize = true, UseMnemonic = false, BackColor = Color.Transparent };
        readonly HandControl stop; readonly float k;
        internal Banner(Action stopped)
        {
            k = Native.ScaleAt(Screen.PrimaryScreen.Bounds.Location); FormBorderStyle = FormBorderStyle.None; BackColor = Look.Red;
            Text1.Font = Look.Font(13 * k, true); Text1.ForeColor = Color.White; Text1.Location = new Point((int)(12 * k), (int)(8 * k));
            stop = new HandControl { Text = Texts.Get.Stop, Font = Look.Font(13 * k, true), Size = new Size((int)(64 * k), (int)(24 * k)), NeedsHand = false };
            stop.Pressed += stopped; Controls.Add(Text1); Controls.Add(stop);
        }
        internal void Say(string text)
        {
            if (Text1.Text != text) Text1.Text = text;
            var area = Screen.PrimaryScreen.Bounds;
            var size = new Size(Text1.PreferredSize.Width + stop.Width + (int)(32 * k), (int)(36 * k));
            var at = new Rectangle(new Point(area.Left + (area.Width - size.Width) / 2, area.Top + (int)(4 * k)), size);
            if (Bounds != at) { Bounds = at; stop.Location = new Point(size.Width - stop.Width - (int)(8 * k), (size.Height - stop.Height) / 2); }
            if (!Visible) Show();
        }
    }

    /// Everything here may be called from any thread and never waits.
    sealed class Ui
    {
        readonly Control post = new Control();
        readonly Dictionary<string, Panel> open = new Dictionary<string, Panel>();
        readonly List<Overlay> edges = new List<Overlay>();
        Banner banner; Overlay glow; string note, doing; DateTime doingUntil, glowUntil, rippleAt;
        readonly Timer follow = new Timer { Interval = 16 };
        volatile Rectangle[] covers = new Rectangle[0];

        internal Ui() { post.CreateControl(); var h = post.Handle; follow.Tick += (s, e) => Follow(); }
        void Run(Action a) { try { post.BeginInvoke(new Action(() => { try { a(); } catch (Exception e) { Program.Note(e); } })); } catch (InvalidOperationException) { } }

        /// A point on one of the helper's windows: no step goes there.
        internal bool Covers(Point p) { return covers.Any(r => Rectangle.Inflate(r, 8, 8).Contains(p)); }
        void Places() { covers = open.Values.Select(p => p.Bounds).Concat(banner != null && banner.Visible ? new[] { banner.Bounds } : new Rectangle[0]).ToArray(); }

        void Show(string id, Panel p) { p.FormClosed += (s, e) => { open.Remove(id); Places(); }; open[id] = p; p.Open(); Places(); System.Media.SystemSounds.Asterisk.Play(); }
        internal void CloseWindow(string id) { Run(() => { Panel p; if (open.TryGetValue(id, out p)) p.Close(); }); }

        static void Who(Panel p, Caller c)
        {
            var t = Texts.Get;
            p.Add("AI: " + Texts.AiName(c.Ai) + (c.Verified ? " (" + c.Signer + ")" : " · " + t.Unverified), 14, c.Verified ? (Color?)null : Look.Warn);
        }

        internal void AskSession(Waiting w, Action<Answer> done)
        {
#if TESTBUILD
            if (TestBuild.Answers(w)) { System.Threading.ThreadPool.QueueUserWorkItem(x => done(TestBuild.Session(w))); return; }
#endif
            Run(() =>
            {
                var t = Texts.Get; var c = w.Caller; var a = new Answer { Minutes = 30, Live = w.Live && c.Verified, Background = w.Background, FreeRun = w.Live && c.Verified && w.Apps.Count > 0 };
                var p = new Panel(t.Title, 520);
                Who(p, c);
                p.Add(t.Program + ": " + Rules.Clip(c.Program, 160), 12, Look.Dim); p.Add(t.Tab + ": " + Rules.Clip(c.TabCommand, 160), 12, Look.Dim, false, 8);
                if (w.Apps.Count == 0) p.Add(t.Whole, 14, Look.Warn);
                else { p.Add(t.AppsLabel, 14, null, true, 2); foreach (var id in w.Apps) { string n = Apps.NameOf(id); p.Add("• " + (n == null ? id + " (" + t.Missing + ")" : Rules.Clip(n, 60) + " (" + id + ")"), 14, n == null ? (Color?)Look.Warn : null, false, 1); } }
                if (w.Reason.Length > 0) p.Add(t.AiSays + " " + w.Reason, 14, Look.Dim, false, 8);
                HandControl live = null, free = null, full = null, behind = null, allow = null; var lengths = new List<HandControl>();
                Action sync = () =>
                {
                    if (live != null) a.Live = live.Checked;
                    if (free != null) { free.Enabled = a.Live; a.FreeRun = a.Live && free.Checked; }
                    if (full != null) { full.Enabled = a.FreeRun; a.FullTrust = a.FreeRun && full.Checked; }
                    if (behind != null) { behind.Enabled = a.Live; a.Background = a.Live && behind.Checked; }
                    foreach (var b in lengths) { b.Enabled = a.FreeRun; b.Main = (int)b.Tag == a.Minutes; b.Invalidate(); }
                    foreach (var b in new[] { free, full, behind }) if (b != null) b.Invalidate();
                    if (allow != null) { allow.Text = a.FreeRun ? string.Format(t.AllowFree, a.Minutes) : a.Live ? t.AllowAsk : t.Allow; allow.Invalidate(); }
                };
                if (w.Live)
                {
                    live = p.Check(t.Live, a.Live, sync); p.Add(t.LiveNote, 12, Look.Dim);
                    if (w.Background) { behind = p.Check(t.Behind, true, sync); p.Add(t.BehindNote, 12, Look.Dim); }
                    if (c.Verified)
                    {
                        free = p.Check(t.Free, a.FreeRun, sync);
                        var row = p.Row();
                        foreach (int m in Broker.Minutes) { int mm = m; var b = p.Button(row, string.Format(t.Minutes, m), m == a.Minutes, true, 78, () => { a.Minutes = mm; sync(); }); b.Tag = m; lengths.Add(b); }
                        p.Add(w.Apps.Count == 0 ? t.FreeAll : t.FreeListed, 12, Look.Dim);
                        full = p.Check(t.Full, false, sync); p.Add(t.FullNote, 12, Look.Dim);
                    }
                }
                p.Add(t.Duration + " " + t.StopKey, 12, Look.Dim, false, 2); p.Add(t.WindowsNote, 12, Look.Dim, false, 10);
                var foot = p.Row(); foot.Margin = new Padding(0);
                allow = p.Button(foot, t.Allow, true, true, 330, () => { a.Allow = true; p.Close(); done(a); });
                p.Button(foot, t.Deny, false, false, 120, () => { p.Close(); done(null); });
                sync();
                Show(w.Id, p);
            });
        }

        internal void AskStep(Waiting w, List<Line> lines, Bitmap picture, Action<bool?> done)
        {
#if TESTBUILD
            if (TestBuild.LeftOpen(w)) return;
            if (TestBuild.Answers(w)) { TestBuild.Note(lines); System.Threading.ThreadPool.QueueUserWorkItem(x => done(true)); return; }
#endif
            Run(() =>
            {
                var t = Texts.Get; var p = new Panel(t.Step, 460);
                Who(p, w.Caller);
                foreach (var l in lines) p.Add(l.Text, 14, l.Warn ? (Color?)Look.Warn : null);
                if (picture != null) p.Add(picture);
                var foot = p.Row(); foot.Margin = new Padding(0);
                p.Button(foot, t.Allow, true, true, 220, () => { p.Close(); done(true); });
                p.Button(foot, t.Deny, false, false, 120, () => { p.Close(); done(false); });
                if (w.Trust != null) { p.Until = DateTime.UtcNow.AddSeconds(Rules.TrustSeconds); p.Unanswered = () => { p.Close(); done(null); }; }
                Show(w.Id, p);
            });
        }

        internal void AskHandoff(Waiting w, Action done)
        {
            Run(() =>
            {
                var t = Texts.Get; var p = new Panel(t.Handoff, 420);
                Who(p, w.Caller); p.Add(t.AiSays + " " + w.Reason); p.Add(t.HandoffNote, 12, Look.Dim, false, 10);
                p.Button(p.Row(), t.Done, true, true, 260, () => { p.Close(); done(); });
                Show(w.Id, p);
                var area = ((Screen)p.Tag).WorkingArea; p.Location = new Point(area.Right - p.Width - 16, area.Bottom - p.Height - 16); Places();     // out of the way: the person works now
            });
        }

        // -- while a session is live --------------------------------------------------------------------------------------------
        internal void Note(string text) { Run(() => { note = text; Draw(); }); }
        internal void Step(Step s)
        {
            Run(() =>
            {
                note = null; string verb; Texts.Get.Verb.TryGetValue(s.Tool, out verb);
                doing = string.IsNullOrEmpty(s.Intent) ? verb : s.Intent; doingUntil = DateTime.UtcNow.AddSeconds(6);
                if (s.At.HasValue && Program.Broker.FxCursor) { glowUntil = DateTime.UtcNow.AddSeconds(2.5); follow.Start(); }
                Draw();
            });
        }
        internal void Ripple(Point p) { Run(() => { rippleAt = DateTime.UtcNow; glowUntil = rippleAt.AddSeconds(1.5); }); }
        internal void Refresh() { Run(Draw); }

        void Draw()
        {
            string text = Program.Broker.BannerText();
            if (text == null) { note = doing = null; if (banner != null) { banner.Close(); banner = null; } }
            else
            {
                if (doing != null && DateTime.UtcNow > doingUntil) doing = null;
                if (banner == null) banner = new Banner(() => System.Threading.ThreadPool.QueueUserWorkItem(x => Program.Broker.StopAll("stop_button")));
                banner.Say(note ?? (doing == null ? text : text + "  —  " + doing));
            }
            Places();
            bool frame = Program.Broker.ShowsFrame;
            if (frame && edges.Count == 0)
                foreach (var s in Screen.AllScreens)
                {
                    var b = s.Bounds; int w = Math.Max(3, (int)(4 * Native.ScaleAt(b.Location)));
                    foreach (var r in new[] { new Rectangle(b.Left, b.Top, b.Width, w), new Rectangle(b.Left, b.Bottom - w, b.Width, w), new Rectangle(b.Left, b.Top, w, b.Height), new Rectangle(b.Right - w, b.Top, w, b.Height) })
                    { var o = new Overlay(Look.Accent, 0.75); edges.Add(o); o.Show(); o.Bounds = r; }
                }
            else if (!frame && edges.Count > 0) { foreach (var o in edges) o.Close(); edges.Clear(); }
        }

        void Follow()
        {
            double left = (glowUntil - DateTime.UtcNow).TotalSeconds;
            if (left <= 0 || Program.Broker.BannerText() == null) { follow.Stop(); if (glow != null) { glow.Close(); glow = null; } return; }
            if (glow == null) { glow = new Overlay(Look.Accent, 0.6); glow.Show(); }
            Native.POINT p; Native.GetCursorPos(out p);
            float k = Native.ScaleAt(new Point(p.X, p.Y)); double wave = (DateTime.UtcNow - rippleAt).TotalSeconds;
            glow.Ring(new Point(p.X, p.Y), (int)((wave < 0.35 ? 18 + 26 * wave / 0.35 : 18) * k), Math.Max(3, (int)(4 * k)));
            glow.Opacity = Math.Min(0.6, left);
        }
    }
}
