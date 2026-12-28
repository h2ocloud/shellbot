// The window the end-to-end test of "Operate this computer" works in (tests_computer_win_live.py). It writes what really happened to it
// into the file named on its command line, so the test does not have to believe the helper.
using System;
using System.Drawing;
using System.IO;
using System.Windows.Forms;

static class Target
{
    [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr v);
    [STAThread]
    static void Main(string[] a)
    {
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        string log = a[0];
        Action<string> say = s => File.AppendAllText(log, s + "\n");
        var f = new Form { Text = "SBC test window", StartPosition = FormStartPosition.Manual, Location = new Point(200, 160), ClientSize = new Size(620, 420), KeyPreview = true };
        Func<string, int, int, Button> button = (t, x, y) => { var b = new Button { Text = t, Location = new Point(x, y), Size = new Size(120, 40) }; b.Click += (s, e) => say("click " + t); f.Controls.Add(b); return b; };
        button("Next", 20, 20); button("Delete", 160, 20); button("Send", 300, 20);
        var box = new TextBox { Location = new Point(20, 80), Width = 400, AccessibleName = "Notes" }; box.TextChanged += (s, e) => say("text " + box.Text); f.Controls.Add(box);
        var pass = new TextBox { Location = new Point(20, 120), Width = 400, UseSystemPasswordChar = true, AccessibleName = "Password" }; pass.TextChanged += (s, e) => say("password " + pass.Text.Length); f.Controls.Add(pass);
        var check = new CheckBox { Text = "Remember", Location = new Point(440, 80), Width = 160 }; check.CheckedChanged += (s, e) => say("check " + check.Checked); f.Controls.Add(check);
        var list = new ListBox { Location = new Point(20, 170), Size = new Size(260, 200) }; for (int i = 1; i <= 60; i++) list.Items.Add("Row " + i); f.Controls.Add(list);
        list.MouseWheel += (s, e) => say("wheel " + e.Delta);
        var pad = new Panel { Location = new Point(320, 170), Size = new Size(260, 200), BackColor = Color.LightSteelBlue, AccessibleName = "Pad" };
        Point from = Point.Empty; pad.MouseDown += (s, e) => { from = e.Location; say("down " + e.Button + " " + e.Clicks); }; pad.MouseUp += (s, e) => say("up " + (e.X - from.X) + " " + (e.Y - from.Y)); f.Controls.Add(pad);
        f.KeyDown += (s, e) => { if (e.KeyCode != Keys.ControlKey && e.KeyCode != Keys.ShiftKey && e.KeyCode != Keys.ProcessKey && e.KeyCode != Keys.Packet) say("key " + (e.Control ? "ctrl+" : "") + (e.Shift ? "shift+" : "") + e.KeyCode); };
        f.FormClosing += (s, e) => say("closing");
        f.Shown += (s, e) => say("shown");
        Application.Run(f);
    }
}
