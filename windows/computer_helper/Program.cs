// ShellBot Computer for Windows: the helper that looks at the screen and uses the mouse and the keyboard for an AI in a ShellBot tab.
// It takes one JSON line per request on a named pipe that only this account may open, and decides everything itself.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Pipes;
using System.Linq;
using System.Reflection;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("ShellBot Computer")]
[assembly: AssemblyProduct("ShellBot Computer")]
[assembly: AssemblyVersion("0.1.0.0")]

namespace ShellBotComputer
{
    static class Program
    {
        internal const string Version = "0.1.0-win";
        internal static readonly int Pid = System.Diagnostics.Process.GetCurrentProcess().Id;
        internal static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = int.MaxValue, RecursionLimit = 20 };
        internal static Broker Broker; internal static Ui Ui;
        static readonly string Folder = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".config", "shellframe", "computer-use");
        const int MaxLine = 64 * 1024, MaxClients = 32;
        static int clients; static readonly HashSet<int> shellBots = new HashSet<int>();

        /// One name for each account and each ShellBot folder: computer_upstream_win.pipe_name makes the same one.
        internal static string PipeName(string profile, string root) { return "shellbot-computer-" + Audit.Hash(profile.ToLowerInvariant() + "|" + root.ToLowerInvariant()).Substring(0, 24); }

        [STAThread]
        static int Main(string[] args)
        {
            Native.SetProcessDpiAwarenessContext(new IntPtr(-4));
            if (args.Contains("--version")) { Console.WriteLine(Version); return 0; }
            if (args.Contains("--selftest")) return SelfTest.Run();
            string name = PipeName(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), Procs.Root);
            bool first;
            using (new Mutex(true, "Local\\" + name, out first))
            {
                if (!first) return 0;
                // an error in a window goes to the error file, never into a box of .NET's on the person's screen
                Application.SetUnhandledExceptionMode(UnhandledExceptionMode.CatchException);
                Application.ThreadException += (s, e) => Note(e.Exception);
                Broker = new Broker(new Audit(Path.Combine(Folder, "audit")));
                Ui = new Ui();
                StopKey.Start();
                SystemEvents.SessionSwitch += (s, e) => { if (e.Reason == SessionSwitchReason.SessionLock || e.Reason == SessionSwitchReason.ConsoleDisconnect || e.Reason == SessionSwitchReason.SessionLogoff) Broker.StopAll("screen_locked"); };
                SystemEvents.PowerModeChanged += (s, e) => { if (e.Mode == PowerModes.Suspend) Broker.StopAll("sleep"); };
                var tick = new System.Windows.Forms.Timer { Interval = 1000 };
                tick.Tick += (s, e) => ThreadPool.QueueUserWorkItem(x => Second());
                tick.Start();
                var t = new Thread(() => Listen(name)) { IsBackground = true };
                t.SetApartmentState(ApartmentState.MTA); t.Start();
                Application.Run();
            }
            return 0;
        }

        static int busy;
        static void Second()
        {
            if (Interlocked.Exchange(ref busy, 1) == 1) return;
            try
            {
                Broker.Tick();
#if TESTBUILD
                GC.Collect();                                          // what only lives by luck goes at once
#endif
                if (Broker.AnyLive) { Hands.Watch(); Ui.Refresh(); }
                int[] seen; lock (shellBots) seen = shellBots.ToArray();
                if (Broker.Idle || (seen.Length > 0 && !seen.Any(Procs.IsShellBot))) { Broker.StopAll("shellbot_closed"); Environment.Exit(0); }
            }
            catch (Exception e) { Note(e); }
            finally { busy = 0; }
        }

        // -- the pipe ---------------------------------------------------------------------------------------------------------
        static void Listen(string name)
        {
            var who = new PipeSecurity();
            who.AddAccessRule(new PipeAccessRule(new SecurityIdentifier(WellKnownSidType.NetworkSid, null), PipeAccessRights.FullControl, AccessControlType.Deny));
            who.AddAccessRule(new PipeAccessRule(WindowsIdentity.GetCurrent().User, PipeAccessRights.FullControl, AccessControlType.Allow));
            while (true)
            {
                try
                {
                    var pipe = new NamedPipeServerStream(name, PipeDirection.InOut, NamedPipeServerStream.MaxAllowedServerInstances, PipeTransmissionMode.Byte, PipeOptions.Asynchronous, 65536, 1 << 20, who);
                    pipe.WaitForConnection();
                    if (Interlocked.Increment(ref clients) > MaxClients) { Interlocked.Decrement(ref clients); pipe.Dispose(); continue; }
                    var t = new Thread(() => { try { Serve(pipe); } catch (Exception e) { Note(e); } finally { Interlocked.Decrement(ref clients); pipe.Dispose(); } }) { IsBackground = true };
                    t.SetApartmentState(ApartmentState.MTA); t.Start();
                }
                catch (Exception e) { Note(e); Thread.Sleep(500); }
            }
        }

        static void Serve(NamedPipeServerStream pipe)
        {
            var buf = new byte[65536]; var line = new MemoryStream();
            while (true)
            {
                var wait = pipe.BeginRead(buf, 0, buf.Length, null, null);
                if (!wait.AsyncWaitHandle.WaitOne(300000)) return;
                int n = pipe.EndRead(wait), from = 0;
                if (n == 0) return;
                for (int i = 0; i < n; i++)
                    if (buf[i] == 10)
                    {
                        line.Write(buf, from, i - from); from = i + 1;
                        Answer(pipe, line.ToArray()); line.SetLength(0);
                    }
                line.Write(buf, from, n - from);
                if (line.Length > MaxLine) { Send(pipe, null, Reply.Fail("line_too_long", "The request is too long.")); return; }
            }
        }

        static void Answer(NamedPipeServerStream pipe, byte[] raw)
        {
            object id = null; Reply r;
            Dictionary<string, object> q = null;
            try { q = Json.DeserializeObject(new UTF8Encoding(false, true).GetString(raw)) as Dictionary<string, object>; } catch (Exception) { }
            string tool = Broker.Str(q, "tool");
            if (tool == null) r = Reply.Fail("bad_request", "The request is not a JSON object with a \"tool\".");
            else
            {
                q.TryGetValue("id", out id);
                object v; q.TryGetValue("args", out v);
                object fx; q.TryGetValue("fx", out fx);
                var f = fx as Dictionary<string, object>;
                if (f != null) { Broker.FxCursor = !(f.ContainsKey("cursor") && false.Equals(f["cursor"])); Broker.FxScreen = !(f.ContainsKey("screen") && false.Equals(f["screen"])); }
                // found out anew for every request: the program at the other end is the one the system names
                uint pid; Caller c = Native.GetNamedPipeClientProcessId(pipe.SafePipeHandle, out pid) ? Caller.Identify((int)pid) : null;
                if (c != null && c.ShellBotPid != 0) lock (shellBots) shellBots.Add(c.ShellBotPid);
                r = Broker.Handle(c, tool, v as Dictionary<string, object>);
            }
            Send(pipe, id, r);
        }

        static void Send(NamedPipeServerStream pipe, object id, Reply r)
        {
            var o = new Dictionary<string, object> { { "id", id }, { "ok", r.Ok }, { "status", r.Status } };
            if (r.Result != null) o["result"] = r.Result;
            if (r.Error != null) o["error"] = r.Error;
            var b = Encoding.UTF8.GetBytes(Json.Serialize(o) + "\n");
            try { pipe.Write(b, 0, b.Length); pipe.Flush(); pipe.WaitForPipeDrain(); } catch (IOException) { }
        }

        /// The helper's own errors, for whoever maintains it. Never a request's content.
        internal static void Note(Exception e)
        {
            try
            {
                string f = Path.Combine(Folder, "helper-errors.log");
                if (File.Exists(f) && new FileInfo(f).Length > 200000) File.Delete(f);
                File.AppendAllText(f, DateTime.Now.ToString("s") + " " + e.GetType().Name + ": " + e.Message + "\n" + e.StackTrace + "\n");
            }
            catch (Exception) { }
        }
    }

    /// Ctrl+Alt+Esc ends everything, whatever has the focus.
    /// It has a thread of its own and no window: nothing the windows do can hold it up, and no object holds it that could be collected
    /// (a key that belonged to a window object went away with it after a while: measured). Without the key nothing past `status` is allowed.
    static class StopKey
    {
        internal static void Start()
        {
            var ready = new ManualResetEvent(false);
            var t = new Thread(() =>
            {
                try
                {
                    Program.Broker.StopKeyOk = Native.RegisterHotKey(IntPtr.Zero, 1, 0x4000 | 1 | 2, 0x1B);
                    ready.Set();
                    Native.MSG m;
                    while (Program.Broker.StopKeyOk && Native.GetMessage(out m, IntPtr.Zero, 0, 0) > 0)
                        if (m.message == 0x312) try { Program.Broker.StopAll("stop_key"); } catch (Exception e) { Program.Note(e); Environment.Exit(1); }
                }
                finally { Program.Broker.StopKeyOk = false; Program.Broker.StopAll("stop_key_lost"); }
            }) { IsBackground = true, Priority = ThreadPriority.Highest };
            t.Start();
            ready.WaitOne(3000);
        }
    }
}
