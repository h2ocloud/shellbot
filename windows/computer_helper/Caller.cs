// Who is asking: found out from the process that holds the other end of the pipe and the programs above it, never from what it says.
// A ShellBot tab is a direct child of the ShellBot process; the AI program is the first one on the way up whose signature is known.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;

namespace ShellBotComputer
{
    sealed class Proc { internal int Pid, Parent; internal long Started; internal string Path = ""; }

    static class Procs
    {
        /// ShellBot's own folder: the helper sits in <folder>\build\computer.
        internal static string Root = System.IO.Path.GetFullPath(AppDomain.CurrentDomain.BaseDirectory + @"..\..").TrimEnd('\\');
#if TESTBUILD
        static Procs() { Root = Environment.GetEnvironmentVariable("SBC_TEST_ROOT") ?? Root; }
#endif

        internal static long StartedAt(int pid)
        {
            IntPtr h = Native.OpenProcess(Native.QUERY_LIMITED, false, pid);
            if (h == IntPtr.Zero) return 0;
            try { long c, e, k, u; return Native.GetProcessTimes(h, out c, out e, out k, out u) ? c : 0; }
            finally { Native.CloseHandle(h); }
        }

        internal static string ImagePath(int pid)
        {
            IntPtr h = Native.OpenProcess(Native.QUERY_LIMITED, false, pid);
            if (h == IntPtr.Zero) return null;
            try { var s = new StringBuilder(1024); int n = s.Capacity; return Native.QueryFullProcessImageName(h, 0, s, ref n) ? s.ToString() : null; }
            finally { Native.CloseHandle(h); }
        }

        internal static string CommandLine(int pid)
        {
            IntPtr h = Native.OpenProcess(Native.QUERY_LIMITED, false, pid);
            if (h == IntPtr.Zero) return "";
            IntPtr buf = Marshal.AllocHGlobal(65536 + 16);
            try
            {
                int ret;
                if (Native.NtQueryInformationProcess(h, 60, buf, 65536 + 16, out ret) != 0) return "";
                int len = (ushort)Marshal.ReadInt16(buf);
                IntPtr p = Marshal.ReadIntPtr(buf, IntPtr.Size);
                return p == IntPtr.Zero ? "" : Marshal.PtrToStringUni(p, len / 2);
            }
            finally { Marshal.FreeHGlobal(buf); Native.CloseHandle(h); }
        }

        /// The token's integrity level (0x2000 medium, 0x3000 elevated); -1 when it cannot be read.
        internal static int Integrity(int pid)
        {
            IntPtr h = Native.OpenProcess(Native.QUERY_LIMITED, false, pid), t;
            if (h == IntPtr.Zero) return -1;
            try
            {
                if (!Native.OpenProcessToken(h, 8, out t)) return -1;
                IntPtr buf = Marshal.AllocHGlobal(256);
                try
                {
                    int ret;
                    if (!Native.GetTokenInformation(t, 25, buf, 256, out ret)) return -1;
                    IntPtr sid = Marshal.ReadIntPtr(buf);
                    int n = Marshal.ReadByte(Native.GetSidSubAuthorityCount(sid));
                    return Marshal.ReadInt32(Native.GetSidSubAuthority(sid, (uint)(n - 1)));
                }
                finally { Marshal.FreeHGlobal(buf); Native.CloseHandle(t); }
            }
            finally { Native.CloseHandle(h); }
        }
        static readonly int own = Integrity(System.Diagnostics.Process.GetCurrentProcess().Id);
        /// Windows drops input sent to a program that runs as administrator, without an error: such a step is refused instead.
        internal static bool AboveUs(int pid) { int i = Integrity(pid); return i < 0 || i > own; }

        // -- ShellBot --------------------------------------------------------------------------------------
        static readonly Dictionary<string, bool> shellBots = new Dictionary<string, bool>();
        /// A Python program running this ShellBot's own main.py.
        internal static bool IsShellBot(int pid)
        {
            string path = ImagePath(pid);
            if (path == null || !System.IO.Path.GetFileName(path).StartsWith("python", StringComparison.OrdinalIgnoreCase)) return false;
            string key = pid + ":" + StartedAt(pid);
            lock (shellBots)
            {
                bool v;
                if (!shellBots.TryGetValue(key, out v)) shellBots[key] = v = RunsMain(CommandLine(pid));
                return v;
            }
        }
        internal static bool RunsMain(string cmd)
        {
            var m = Regex.Match(cmd ?? "", "^\\s*(?:\"[^\"]*\"|\\S+)\\s+(?:-[A-Za-z]\\S*\\s+)*(?:\"([^\"]+)\"|(\\S+))");
            if (!m.Success) return false;
            string s = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value;
            try { return string.Equals(System.IO.Path.GetFullPath(s), Root + @"\main.py", StringComparison.OrdinalIgnoreCase); } catch (Exception) { return false; }
        }

        /// From `pid` up to the top. A parent that started after its child is another program with a number used again: the chain ends there.
        internal static List<Proc> Chain(int pid)
        {
            var parents = new Dictionary<int, int>();
            IntPtr snap = Native.CreateToolhelp32Snapshot(2, 0);
            try
            {
                var e = new Native.PROCESSENTRY32 { size = (uint)Marshal.SizeOf(typeof(Native.PROCESSENTRY32)) };
                for (bool ok = Native.Process32First(snap, ref e); ok; ok = Native.Process32Next(snap, ref e)) parents[(int)e.pid] = (int)e.parent;
            }
            finally { Native.CloseHandle(snap); }
            var chain = new List<Proc>();
            long child = long.MaxValue;
            while (pid > 4 && chain.Count < 32)
            {
                long at = StartedAt(pid);
                if (at == 0 || at > child) break;
                int parent;
                parents.TryGetValue(pid, out parent);
                chain.Add(new Proc { Pid = pid, Parent = parent, Started = at, Path = ImagePath(pid) ?? "" });
                child = at; pid = parent;
            }
            return chain;
        }
    }

    static class Signature
    {
        static readonly Dictionary<string, string> cache = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        /// The organisation a file is signed by, when Windows trusts the signature; else "".
        internal static string Signer(string path)
        {
            string key;
            try { var f = new FileInfo(path); key = path + "|" + f.Length + "|" + f.LastWriteTimeUtc.Ticks; } catch (Exception) { return ""; }
            lock (cache) { string v; if (cache.TryGetValue(key, out v)) return v; }
            string who = "";
            try
            {
                if (Trusted(path))
                {
                    var m = Regex.Match(X509Certificate.CreateFromSignedFile(path).Subject, "(?:^|, )O=(?:\"([^\"]+)\"|([^,]+))");
                    who = m.Groups[1].Success ? m.Groups[1].Value : m.Groups[2].Value;
                }
            }
            catch (Exception) { }
            lock (cache) cache[key] = who;
            return who;
        }

        static bool Trusted(string path)
        {
            var file = new Native.WINTRUST_FILE_INFO { size = (uint)Marshal.SizeOf(typeof(Native.WINTRUST_FILE_INFO)), path = path };
            IntPtr p = Marshal.AllocHGlobal((int)file.size);
            Marshal.StructureToPtr(file, p, false);
            // no window, no network: revocation is not looked up
            var d = new Native.WINTRUST_DATA { size = (uint)Marshal.SizeOf(typeof(Native.WINTRUST_DATA)), ui = 2, revocation = 0, choice = 1, info = p, state = 1, provFlags = 0x1000 | 0x10 };
            var action = new Guid("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");
            try
            {
                bool ok = Native.WinVerifyTrust(new IntPtr(-1), ref action, ref d) == 0;
                d.state = 2;
                Native.WinVerifyTrust(new IntPtr(-1), ref action, ref d);
                return ok;
            }
            finally { Marshal.DestroyStructure(p, typeof(Native.WINTRUST_FILE_INFO)); Marshal.FreeHGlobal(p); }
        }
    }

    sealed class Caller
    {
        internal string Kind = "not_in_tab";      // in_tab, not_in_tab, app (ShellBot itself)
        internal string Ai = "unknown", Program = "", Signer = "", TabCommand = "";
        internal bool Verified;
        /// The tab: ShellBot's process and the tab's first process, each with its start time.
        internal string Pane;
        internal int ShellBotPid;

        sealed class Known { internal string Ai, Exe, Org; }
        static readonly Known[] Ais = {
            new Known { Ai = "claude", Exe = "claude", Org = "Anthropic, PBC" },
            new Known { Ai = "codex", Exe = "codex", Org = "OpenAI OpCo, LLC" }, new Known { Ai = "codex", Exe = "codex", Org = "OpenAI, L.L.C." },
            new Known { Ai = "grok", Exe = "grok", Org = "X Corp." }, new Known { Ai = "grok", Exe = "grok", Org = "X.AI Corp." }, new Known { Ai = "grok", Exe = "grok", Org = "X.AI LLC" },
            new Known { Ai = "agy", Exe = "agy", Org = "Google LLC" }, new Known { Ai = "agy", Exe = "antigravity", Org = "Google LLC" } };

        internal static Caller Identify(int pid)
        {
            var c = new Caller();
            var chain = Procs.Chain(pid);
            if (chain.Count == 0) return null;
            c.Program = chain[0].Path;
            int sb = chain.FindIndex(p => Procs.IsShellBot(p.Pid));
            if (sb == 0) { c.Kind = "app"; c.ShellBotPid = chain[0].Pid; return c; }
            var tab = sb > 0 ? chain.Take(sb).ToList() : chain;
            foreach (var p in tab)
            {
                string file = Path.GetFileNameWithoutExtension(p.Path).ToLowerInvariant();
                var named = Ais.Where(a => file == a.Exe || file.StartsWith(a.Exe + "-") || file.StartsWith(a.Exe + ".")).ToList();
                if (named.Count > 0)
                {
                    string who = Signature.Signer(p.Path);
                    c.Ai = named[0].Ai; c.Program = p.Path; c.Signer = who;
                    c.Verified = named.Any(a => string.Equals(a.Org, who, StringComparison.OrdinalIgnoreCase));
                    break;
                }
                if (file == "pi" || file == "opencode") { c.Ai = file; c.Program = p.Path; break; }
                if (file == "node" || file == "bun")
                {
                    string cmd = Procs.CommandLine(p.Pid).ToLowerInvariant();
                    var m = Regex.Match(cmd, @"[\\/](claude-code|codex|grok|opencode|pi-coding-agent)[\\/]");
                    if (m.Success) { c.Ai = m.Groups[1].Value.Replace("claude-code", "claude").Replace("pi-coding-agent", "pi"); c.Program = p.Path; break; }
                }
            }
            if (sb < 0) return c;
            var shell = chain[sb]; var root = chain[sb - 1];
            // the venv's launcher and the Python it starts are both "ShellBot": the tab hangs under the last one
            c.Kind = "in_tab"; c.ShellBotPid = shell.Pid;
            c.Pane = shell.Pid + ":" + root.Pid + ":" + root.Started;
            c.TabCommand = Procs.CommandLine(root.Pid);
            return c;
        }

        internal Dictionary<string, object> Facts()
        { return new Dictionary<string, object> { { "kind", Kind }, { "ai", Ai }, { "verified", Verified } }; }
    }
}
