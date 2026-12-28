// The audit log: one JSON line per decision, a file a day, every line with the SHA-256 of the one before it.
// It never holds typed text or a picture: who asked what, what was decided, and the app and the name of the control.
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace ShellBotComputer
{
    sealed class Audit
    {
        internal static readonly string Genesis = new string('0', 64);
        readonly string dir; readonly object gate = new object(); string last;
        internal Audit(string dir)
        {
            this.dir = dir;
            last = Genesis;
            try
            {
                Directory.CreateDirectory(dir);
                foreach (var f in Directory.GetFiles(dir, "*.jsonl").OrderByDescending(x => x, StringComparer.Ordinal))
                { var line = File.ReadLines(f, Encoding.UTF8).LastOrDefault(l => l.Length > 0); if (line != null) { last = Hash(line); break; } }
            }
            catch (Exception) { }
        }
        internal static string Hash(string line) { using (var h = SHA256.Create()) return string.Concat(h.ComputeHash(Encoding.UTF8.GetBytes(line)).Select(b => b.ToString("x2"))); }

        internal void Record(Caller c, string tool, Reply r)
        {
            var o = new Dictionary<string, object> {
                { "time", DateTime.UtcNow.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'") }, { "caller", c == null ? null : c.Kind }, { "ai", c == null ? null : c.Ai }, { "pane", c == null ? null : c.Pane },
                { "tool", tool }, { "tier", r.Tier }, { "decision", (r.Ok ? "" : "refused:") + r.Status }, { "session", r.Session }, { "approval", r.Approval },
                { "app", string.IsNullOrEmpty(r.App) ? null : r.App }, { "role", r.Role }, { "title", r.Title } };
            lock (gate)
            {
                o["prev"] = last;
                string line = Program.Json.Serialize(o);
                try { File.AppendAllText(Path.Combine(dir, DateTime.Now.ToString("yyyy-MM-dd") + ".jsonl"), line + "\n", new UTF8Encoding(false)); } catch (Exception) { }
                last = Hash(line);
            }
        }
    }
}
