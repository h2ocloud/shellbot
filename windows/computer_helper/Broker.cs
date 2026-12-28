// The gate: every request of every tab passes here. Who may ask, what runs at once, what waits for the person, and when it all ends.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Threading;

namespace ShellBotComputer
{
    sealed class Session
    {
        internal string Id, Pane, Ai;
        internal bool Verified, Live, FreeRun, FullTrust, Background;
        internal List<string> Apps = new List<string>();
        internal double Ends;
        internal int ShellBotPid;
        internal Element[] Elements = new Element[0];          // of the pane's newest look
        internal int? Seq; internal double SeqAt; internal int FrameW, FrameH; internal Rectangle Display; internal byte[] Thumb;
        internal int BackgroundPid;
        internal string LastApp;
    }

    enum Kind { Request, Step, Handoff }
    enum State { Pending, Running, Done, Denied, Expired, Failed }

    /// Something that waits for the person: a session request, one step, or a hand-over.
    sealed class Waiting
    {
        internal string Id, Pane, SessionId, Error, Trust;
        internal Kind Kind;
        internal State State = State.Pending;
        internal bool Stopped, Cancelled, Unanswered, Auto;
        internal double Created;
        internal Caller Caller;
        internal List<string> Apps = new List<string>(); internal bool Live, Background; internal string Reason = "";
        internal Step Step;
        internal Dictionary<string, object> Result = new Dictionary<string, object>();
    }

    /// What the person ticked in the request window.
    sealed class Answer { internal bool Allow, Live, FreeRun, FullTrust, Background; internal int Minutes; }

    sealed class Step
    {
        internal string Tool, Text, Intent, App, Button = "left";
        internal Point? At, To; internal int Count = 1, Dy, Dx;
        internal Combo Keys; internal Element Element; internal Hit Hit, Arrival, Drop;
        internal IntPtr Front;
        internal bool Background, After = true, List; internal int Edge = 1280;
        internal string Typed;            // in_field, not_in_field, unsure
    }

    sealed class Reply
    {
        internal bool Ok; internal string Status, Error, Tier, Session, Approval, App, Role, Title;
        internal Dictionary<string, object> Result;
        internal static Reply Fail(string status, string message) { return new Reply { Status = status, Error = message }; }
        internal static Reply Good(string status, Dictionary<string, object> r = null) { return new Reply { Ok = true, Status = status, Result = r ?? new Dictionary<string, object>() }; }
        internal Reply With(Session s, string tier) { Session = s == null ? null : s.Id; Tier = tier; return this; }
    }

    sealed class Broker
    {
        internal const double SessionSeconds = 900, AnswerSeconds = 300, Cooldown = 300, LockSeconds = 1800, KeepSeconds = 3600, WaitSeconds = 30;
        const int PerHour = 10, DeniesToLock = 3;
        internal static readonly int[] Minutes = { 15, 30, 60, 120 };
        static readonly HashSet<string> Reads = new HashSet<string> { "apps", "look", "watch" };
        static readonly HashSet<string> Actions = new HashSet<string> { "click", "drag", "scroll", "type", "key", "press", "set_text", "open" };
        static readonly HashSet<string> Pointed = new HashSet<string> { "click", "drag", "scroll" };

        readonly object gate = new object();
        readonly object acting = new object();                                   // one step at a time on this computer
        readonly Dictionary<string, Session> sessions = new Dictionary<string, Session>();
        readonly Dictionary<string, Waiting> waiting = new Dictionary<string, Waiting>();
        readonly Dictionary<string, double> cooldown = new Dictionary<string, double>();
        readonly List<KeyValuePair<string, double>> asked = new List<KeyValuePair<string, double>>();
        readonly Audit log;
        int denies; double lockedUntil;
        string endReason = ""; int endSeq;
        double lastUse = Hands.Now;
        internal volatile bool StopKeyOk;
        internal bool FxCursor = true, FxScreen = true;
        internal Func<double> Clock = () => Hands.Now;

        internal Broker(Audit log) { this.log = log; }

        internal bool AnyLive { get { lock (gate) return sessions.Values.Any(s => s.Live); } }
        internal bool Idle { get { lock (gate) return sessions.Count == 0 && !waiting.Values.Any(w => w.State == State.Pending || w.State == State.Running) && Clock() - lastUse > 600; } }

        // -- the way in ------------------------------------------------------------------------------------------------------
        internal Reply Handle(Caller c, string tool, Dictionary<string, object> args)
        {
            Reply r;
            try { r = Route(c, tool, args ?? new Dictionary<string, object>()); }
            catch (Exception e) { r = Reply.Fail("failed", "The helper had an error: " + e.GetType().Name + "."); Program.Note(e); }
            if (!(r.Ok && tool == "voice" && Str(args, "action") == "state")) log.Record(c, tool, r);
            return r;
        }

        Reply Route(Caller c, string tool, Dictionary<string, object> a)
        {
            if (c == null) return Reply.Fail("no_peer", "Cannot tell which program is asking.");
            lock (gate) lastUse = Clock();
            if (tool == "status") return Status(c);
            if (tool == "voice") return c.Kind == "app" ? Voice(a) : Reply.Fail("not_from_a_tab", "Only ShellBot itself asks for this.");
            if (tool == "permissions") return c.Kind == "app" ? Reply.Good("already_granted") : Reply.Fail("not_from_a_tab", "Only ShellBot itself asks for this.");
            if (tool != "session_request" && tool != "wait" && tool != "stop" && tool != "ask_human" && !Reads.Contains(tool) && !Actions.Contains(tool))
                return Reply.Fail("not_implemented", "No such tool.");
            if (c.Kind != "in_tab") return Reply.Fail("not_in_tab", "This works only from a ShellBot tab.");
            if (!StopKeyOk && tool != "stop") return Reply.Fail("stop_key_unavailable", "The stop key could not be registered.");
            if (tool == "stop") { EndPane(c.Pane, "ai_stop", true); return Reply.Good("stopped"); }
            if (c.Ai == "unknown") return Reply.Fail("unknown_ai", "The AI program in this tab was not recognised.");
            if (tool == "session_request") return Request(c, a);
            if (tool == "wait") return Wait(c, a);

            Session s; string stop = null;
            lock (gate)
            {
                Sweep();
                if (!sessions.TryGetValue(c.Pane, out s)) return Reply.Fail("no_session", "This tab has no session.");
                var hand = waiting.Values.FirstOrDefault(w => w.Kind == Kind.Handoff && w.State == State.Pending);
                if (hand != null && (hand.Pane == c.Pane || Actions.Contains(tool))) stop = tool == "ask_human" ? "handoff_open" : "frozen";
                else if (tool != "ask_human" && !Reads.Contains(tool) && waiting.Values.Any(w => w.State == State.Pending || w.State == State.Running)) stop = "frozen";
            }
            if (s.Ai != c.Ai || s.Verified != c.Verified) return Reply.Fail("ai_mismatch", "The session was given to another AI program.").With(s, null);
            if (stop != null) return Reply.Fail(stop, "Something is waiting for the person.").With(s, null);
            if (tool == "ask_human") return AskHuman(c, s, a);
            if (tool == "apps")
                return Reply.Good("ok", new Dictionary<string, object> { { "apps", Apps.Running().Where(x => !Apps.IsBlocked(x.Id) && (s.Apps.Count == 0 || s.Apps.Contains(x.Id)))
                    .Select(x => new Dictionary<string, object> { { "name", x.Name }, { "bundle_id", x.Id }, { "pid", x.Pid }, { "active", x.Active } }).ToArray() } }).With(s, "L1");
            if (!s.Live) return Reply.Fail("not_live", "This session is not a live one.").With(s, null);
            if (s.Background && tool != "look" && tool != "press" && tool != "set_text") return Reply.Fail("background_only", "This is a background session.").With(s, null);
            if (tool == "look") return Look(s, a);
            if (tool == "watch") return Watch(s, a);
            lock (acting) return Do(c, s, tool, a);
        }

        // -- arguments ----------------------------------------------------------------------------------------------------------
        internal static string Str(Dictionary<string, object> a, string k) { object v; return a != null && a.TryGetValue(k, out v) ? v as string : null; }
        static bool? Bool(Dictionary<string, object> a, string k) { object v; return a.TryGetValue(k, out v) && v is bool ? (bool?)v : null; }
        static double? Num(Dictionary<string, object> a, string k)
        {
            object v;
            if (!a.TryGetValue(k, out v) || v == null || v is bool || v is string) return null;
            try { return Convert.ToDouble(v, System.Globalization.CultureInfo.InvariantCulture); } catch (Exception) { return null; }
        }
        static int Edge(Dictionary<string, object> a) { return (int)Math.Max(512, Math.Min(1600, Num(a, "max_edge") ?? 1280)); }

        // -- status, voice ----------------------------------------------------------------------------------------------------------
        Dictionary<string, object> Describe(Session s)
        {
            return new Dictionary<string, object> { { "id", s.Id }, { "ai", s.Ai }, { "verified", s.Verified }, { "apps", s.Apps.ToArray() }, { "mode", s.Background || !s.Live ? "background" : "foreground" },
                { "foreground_allowed", s.Live && !s.Background }, { "live", s.Live }, { "free_run", s.FreeRun }, { "full_trust", s.FullTrust }, { "background", s.Background }, { "seconds_left", (int)Math.Max(0, s.Ends - Clock()) } };
        }

        Reply Status(Caller c)
        {
            var r = new Dictionary<string, object> { { "version", Program.Version }, { "platform", "windows" }, { "accessibility", true }, { "screen_recording", true }, { "stop_key_ok", StopKeyOk }, { "caller", c.Facts() } };
            lock (gate)
            {
                Sweep();
                Session s;
                if (c.Pane == null) return Reply.Good("ok", r);
                if (sessions.TryGetValue(c.Pane, out s)) r["session"] = Describe(s);
                var w = waiting.Values.FirstOrDefault(x => x.Pane == c.Pane && x.State == State.Pending);
                if (w != null) r[w.Kind == Kind.Handoff ? "pending_handoff" : "pending_approval"] = w.Id;
                if (Clock() < lockedUntil) r["limit"] = new Dictionary<string, object> { { "code", "locked_out" }, { "seconds_left", (int)(lockedUntil - Clock()) } };
            }
            return Reply.Good("ok", r);
        }

        Reply Voice(Dictionary<string, object> a)
        {
            string action = Str(a, "action");
            var r = new Dictionary<string, object> { { "action", action } };
            if (action == "stop") { r["ended"] = StopAll("voice_stop"); return Reply.Good("ok", r); }
            if (action == "state") { lock (gate) { Sweep(); r["sessions"] = sessions.Count; r["end_reason"] = endReason; r["end_seq"] = endSeq; } return Reply.Good("ok", r); }
            if (action == "waiting")
            {
                bool? on = Bool(a, "on");
                if (on == null) return Reply.Fail("bad_args", "\"on\" must be true or false.");
                double left; lock (gate) left = sessions.Values.Where(s => s.Live).Select(s => s.Ends - Clock()).DefaultIfEmpty(0).Max();
                bool shown = on.Value && left > 0;
                string text = shown ? string.Format(Texts.Get.WaitingNote, Math.Max(1, (int)Math.Ceiling(left / 60))) : null;
                Program.Ui.Note(text);
                r["on"] = on.Value; r["shown"] = shown;
                if (shown) { r["text"] = text; r["seconds_left"] = (int)left; }
                return Reply.Good("ok", r);
            }
            return action == "switched" ? Reply.Good("ok", r) : Reply.Fail("bad_args", "Unknown \"action\".");
        }

        // -- a session ------------------------------------------------------------------------------------------------------------------
        static string NewId(string prefix) { return prefix + Guid.NewGuid().ToString("N").Substring(0, 12); }

        Reply Request(Caller c, Dictionary<string, object> a)
        {
            object raw;
            var apps = new List<string>();
            if (a.TryGetValue("apps", out raw) && raw != null)
            {
                var list = raw as object[];
                if (list == null || list.Length > 20 || list.Any(x => !(x is string) || !Apps.IdPattern.IsMatch((string)x))) return Reply.Fail("bad_args", "\"apps\" must be 1 to 20 app ids such as notepad.exe.");
                apps = list.Select(x => Id((string)x)).Distinct().ToList();
            }
            bool live = Bool(a, "live") == true, background = Bool(a, "background") == true;
            if (apps.Count == 0 && !live) return Reply.Fail("bad_args", "\"apps\" is required.");
            if (background && (!live || apps.Count == 0)) return Reply.Fail("bad_args", "\"background\" needs \"live\": true and \"apps\".");
            string blocked = apps.FirstOrDefault(Apps.IsBlocked);
            if (blocked != null) return Reply.Fail("blocked_app", blocked + " is on the block list.");
            Waiting w;
            lock (gate)
            {
                Sweep();
                double now = Clock(), until;
                if (waiting.Values.Any(x => x.Kind == Kind.Handoff && x.State == State.Pending && x.Pane == c.Pane)) return Reply.Fail("handoff_open", "A hand-over is open in this tab.");
                if (now < lockedUntil) return Reply.Fail("locked_out", "Locked for " + (int)(lockedUntil - now) + " more seconds after several denials.");
                if (cooldown.TryGetValue(c.Pane, out until) && now < until) return Reply.Fail("cooldown", "The person denied the last request; ask again in " + (int)(until - now) + " seconds at the earliest.");
                if (waiting.Values.Any(x => x.State == State.Pending || x.State == State.Running)) return Reply.Fail("busy", "Another request is waiting for the person.");
                asked.RemoveAll(x => now - x.Value > 3600);
                if (asked.Count >= PerHour) return Reply.Fail("rate_limited", "At most " + PerHour + " session requests an hour.");
                asked.Add(new KeyValuePair<string, double>(c.Pane, now));
                w = new Waiting { Id = NewId("a-"), Kind = Kind.Request, Pane = c.Pane, Caller = c, Created = now, Apps = apps, Live = live, Background = background, Reason = Rules.Clip(Str(a, "reason"), 300) };
                waiting[w.Id] = w;
            }
            Program.Ui.AskSession(w, answer => Answered(w, answer));
            var r = Reply.Good("waiting_for_person", new Dictionary<string, object> { { "approval_id", w.Id } });
            r.Tier = "L0"; r.Approval = w.Id; r.App = string.Join(",", apps.ToArray());
            return r;
        }
        internal static string Id(string s) { s = s.ToLowerInvariant(); return s.IndexOf('.') < 0 && s != Apps.Taskbar && s != Apps.RunBox && s != Apps.ShellBot && s != Apps.Helper ? s + ".exe" : s; }

        internal void Answered(Waiting w, Answer a)
        {
            lock (gate)
            {
                if (w.State != State.Pending) return;
                double now = Clock();
                if (a == null || !a.Allow)
                {
                    w.State = State.Denied;
                    cooldown[w.Pane] = now + Cooldown;
                    if (++denies >= DeniesToLock) { lockedUntil = now + LockSeconds; denies = 0; }
                }
                else
                {
                    denies = 0;
                    bool live = w.Live && a.Live, free = live && a.FreeRun && w.Caller.Verified;
                    int minutes = Minutes.Contains(a.Minutes) ? a.Minutes : 30;
                    var s = new Session
                    {
                        Id = NewId("s-"), Pane = w.Pane, Ai = w.Caller.Ai, Verified = w.Caller.Verified, Apps = w.Apps, Live = live, FreeRun = free, FullTrust = free && a.FullTrust,
                        Background = live && w.Background && a.Background, Ends = now + (free ? minutes * 60 : SessionSeconds), ShellBotPid = w.Caller.ShellBotPid
                    };
                    sessions[w.Pane] = s;
                    w.SessionId = s.Id; w.State = State.Done;
                    w.Result["session"] = Describe(s);
                }
                Monitor.PulseAll(gate);
            }
            log.Record(w.Caller, "panel", new Reply { Ok = w.State == State.Done, Status = w.State == State.Done ? "allowed" : "denied", Approval = w.Id, Session = w.SessionId, App = string.Join(",", w.Apps.ToArray()) });
            if (AnyLive) Hands.Watch();
            Program.Ui.Refresh();
        }

        // -- waiting --------------------------------------------------------------------------------------------------------------------------
        Reply Wait(Caller c, Dictionary<string, object> a)
        {
            string id = Str(a, "approval_id"), hand = Str(a, "handoff_id");
            if ((id == null) == (hand == null)) return Reply.Fail("bad_args", "Give \"approval_id\" or \"handoff_id\".");
            Waiting w;
            lock (gate)
            {
                Sweep();
                if (!waiting.TryGetValue(id ?? hand, out w) || (w.Kind == Kind.Handoff) != (hand != null)) return Reply.Fail(id != null ? "unknown_approval" : "unknown_handoff", "No such id.");
                if (w.Pane != c.Pane) return Reply.Fail(id != null ? "not_your_approval" : "not_your_handoff", "Another tab asked for this.");
                double until = Clock() + WaitSeconds;
                while ((w.State == State.Pending || w.State == State.Running) && Clock() < until) { Monitor.Wait(gate, 500); Sweep(); }
            }
            var r = Tell(w); r.Approval = w.Id; r.Session = w.SessionId; r.Tier = "L0";
            return r;
        }

        static Reply Tell(Waiting w)
        {
            var ids = new Dictionary<string, object> { { w.Kind == Kind.Handoff ? "handoff_id" : "approval_id", w.Id } };
            Reply r;
            switch (w.State)
            {
                case State.Pending: case State.Running: return Reply.Good("still_waiting", ids);
                case State.Done:
                    if (w.Kind == Kind.Handoff) return Reply.Good("handed_back", ids);
                    foreach (var k in w.Result) ids[k.Key] = k.Value;
                    if (w.Auto) ids["auto"] = "no_answer";
                    return Reply.Good("approved", ids);
                case State.Denied:
                    if (w.Unanswered) { r = Reply.Fail("skipped_no_answer", "Nobody answered, so this step was not done."); ids["money"] = true; }
                    else r = Reply.Fail("denied", w.Stopped ? "The person stopped it." : "The person said no.");
                    if (w.Stopped) { ids["stopped"] = true; if (w.Kind == Kind.Handoff) ids["handoff_over"] = true; }
                    r.Result = ids; return r;
                case State.Expired:
                    r = Reply.Fail("expired", "It is void.");
                    if (w.Cancelled) ids["cancelled"] = true; else if (w.Kind == Kind.Handoff) ids["handoff_over"] = true;
                    r.Result = ids; return r;
                default:
                    r = Reply.Fail(w.Error ?? "failed", (w.Auto ? "It went on by itself" : "The person allowed it") + ", but the step could not be done.");
                    foreach (var k in w.Result) ids[k.Key] = k.Value;
                    r.Result = ids; return r;
            }
        }

        Reply AskHuman(Caller c, Session s, Dictionary<string, object> a)
        {
            string why = Rules.Clip(Str(a, "reason"), 300);
            if (why.Length == 0) return Reply.Fail("bad_args", "\"reason\" is required.");
            Waiting w;
            lock (gate)
            {
                if (waiting.Values.Any(x => x.State == State.Pending || x.State == State.Running)) return Reply.Fail("busy", "Something else is waiting for the person.");
                w = new Waiting { Id = NewId("h-"), Kind = Kind.Handoff, Pane = c.Pane, SessionId = s.Id, Caller = c, Created = Clock(), Reason = why };
                waiting[w.Id] = w;
            }
            Program.Ui.AskHandoff(w, () =>
            {
                lock (gate) { if (w.State != State.Pending) return; w.State = State.Done; Monitor.PulseAll(gate); }
                log.Record(c, "panel", new Reply { Ok = true, Status = "handed_back", Approval = w.Id, Session = s.Id });
            });
            var r = Reply.Good("waiting_for_person", new Dictionary<string, object> { { "handoff_id", w.Id } });
            r.Approval = w.Id; return r.With(s, "L0");
        }

        // -- the end --------------------------------------------------------------------------------------------------------------------------------
        /// Time limits. Called under `gate`.
        void Sweep()
        {
            double now = Clock();
            foreach (var s in sessions.Values.Where(x => now >= x.Ends).ToList()) End(s, "expired");
            foreach (var w in waiting.Values.Where(x => x.State == State.Pending && x.Kind != Kind.Handoff && now - x.Created > AnswerSeconds).ToList()) Close(w, State.Expired);
            foreach (var k in waiting.Where(x => now - x.Value.Created > KeepSeconds && x.Value.State != State.Pending && x.Value.State != State.Running).Select(x => x.Key).ToList()) waiting.Remove(k);
        }
        void Close(Waiting w, State st) { w.State = st; Monitor.PulseAll(gate); Program.Ui.CloseWindow(w.Id); }
        void End(Session s, string why)
        {
            sessions.Remove(s.Pane);
            endReason = why; endSeq++;
            foreach (var w in waiting.Values.Where(x => x.SessionId == s.Id && x.State == State.Pending).ToList())
            {
                w.Stopped = why == "stop_key" || why == "stop_button" || why == "voice_stop"; w.Cancelled = why == "ai_stop";
                Close(w, w.Stopped ? State.Denied : State.Expired);
            }
            Program.Ui.Refresh();
        }
        void EndPane(string pane, string why, bool andRequests)
        {
            lock (gate)
            {
                Session s;
                if (sessions.TryGetValue(pane, out s)) End(s, why);
                if (andRequests) foreach (var w in waiting.Values.Where(x => x.Pane == pane && x.State == State.Pending).ToList()) { w.Cancelled = true; Close(w, State.Expired); }
            }
        }
        /// The stop key, the banner's Stop, by voice, the screen lock, sleep: everything of every tab ends.
        internal int StopAll(string why)
        {
            int n;
            lock (gate)
            {
                n = sessions.Count;
                foreach (var s in sessions.Values.ToList()) End(s, why);
                bool person = why == "stop_key" || why == "stop_button" || why == "voice_stop";
                foreach (var w in waiting.Values.Where(x => x.State == State.Pending).ToList()) { w.Stopped = person; Close(w, person ? State.Denied : State.Expired); }
            }
            if (n > 0 || why == "stop_key") log.Record(null, "end_all", new Reply { Ok = true, Status = why });
            return n;
        }
        /// Every second: time limits, and tabs or a ShellBot that are gone. False: no ShellBot runs any more.
        internal bool Tick()
        {
            lock (gate)
            {
                Sweep();
                foreach (var s in sessions.Values.ToList())
                {
                    var p = s.Pane.Split(':');
                    if (!Procs.IsShellBot(int.Parse(p[0]))) End(s, "shellbot_closed");
                    else if (Procs.StartedAt(int.Parse(p[1])) != long.Parse(p[2])) End(s, "tab_closed");
                }
            }
            return true;
        }
        bool Current(Session s) { lock (gate) { Session x; return sessions.TryGetValue(s.Pane, out x) && x == s && Clock() < s.Ends; } }
        internal string BannerText()
        {
            lock (gate)
            {
                var s = sessions.Values.FirstOrDefault(x => x.Live);
                if (s == null) return null;
                return string.Format(s.Background ? Texts.Get.BannerBackground : Texts.Get.Banner, Texts.AiName(s.Ai), Math.Max(1, (int)Math.Ceiling((s.Ends - Clock()) / 60)));
            }
        }
        internal bool ShowsFrame { get { lock (gate) return FxScreen && sessions.Values.Any(x => x.Live && !x.Background); } }

        // -- looking --------------------------------------------------------------------------------------------------------------------------------------
        Reply Look(Session s, Dictionary<string, object> a)
        {
            string app = Str(a, "app");
            if (s.Background) return LookBehind(s, app == null ? null : Id(app), Bool(a, "focus_only") == true).With(s, "L1");
            if (app != null) return Reply.Fail("bad_args", "\"app\" is for a background session.").With(s, "L1");
            var r = Reply.Good("ok");
            bool ok = Screen(s, r.Result, Edge(a), Bool(a, "elements") ?? true, true, Bool(a, "ocr") == true, s.Thumb);
            if (!Current(s)) return Reply.Fail("session_expired", "The session ended.").With(s, "L1");
            return (ok ? r : Reply.Fail("no_frame", "The screen could not be captured.")).With(s, "L1");
        }

        /// The screen with the front window into `r`; it becomes the pane's newest look.
        bool Screen(Session s, Dictionary<string, object> r, int edge, bool list, bool listKey, bool ocr, byte[] before)
        {
            var front = Machine.FrontApp();
            var f = Machine.Capture(Machine.FrontDisplay());
            if (f == null) return false;
            int w, h;
            var jpeg = Machine.Jpeg(f, edge, out w, out h);
            var items = new List<Element>();
            if (list && front != null) items = Uia.List(Machine.FrontStack(front.Window), f.Display, 150, 1500);
            lock (gate) { s.Seq = f.Seq; s.SeqAt = Clock(); s.FrameW = w; s.FrameH = h; s.Display = f.Display; s.Thumb = f.Thumb; s.Elements = items.ToArray(); }
            r["frame"] = new Dictionary<string, object> { { "seq", f.Seq }, { "width", w }, { "height", h }, { "jpeg_b64", Convert.ToBase64String(jpeg) }, { "changed", Rules.Changed(before, f.Thumb) } };
            if (front != null)
            {
                if (!r.ContainsKey("front_app")) r["front_app"] = new Dictionary<string, object> { { "name", front.Name }, { "bundle_id", front.Id }, { "pid", front.Pid } };
                if (listKey) r["window_title"] = Rules.Clip(Native.TitleOf(front.Window), 120);
            }
            var screens = Machine.Displays();
            r["screen"] = new Dictionary<string, object> { { "index", Array.IndexOf(screens, f.Display) + 1 }, { "of", screens.Length } };
            if (list || listKey) r["elements"] = Rows(items, w, h, f.Display);
            if (ocr) r["ocr"] = Ocr.Read(f).Select(o => { var b = Rules.ToFrame(o.Value, w, h, f.Display); return new Dictionary<string, object> { { "text", o.Key }, { "x", b.X }, { "y", b.Y }, { "w", b.Width }, { "h", b.Height } }; }).ToArray();
            return true;
        }
        static object Rows(IEnumerable<Element> items, int w, int h, Rectangle d)
        {
            return items.Select((e, i) => { var b = Rules.ToFrame(e.Frame, w, h, d); return new Dictionary<string, object> { { "id", i + 1 }, { "role", e.Role }, { "title", e.Title }, { "value", e.Value }, { "x", b.X }, { "y", b.Y }, { "w", b.Width }, { "h", b.Height } }; }).ToArray();
        }

        Reply LookBehind(Session s, string app, bool focusOnly)
        {
            if (app == null || !s.Apps.Contains(app)) return Reply.Fail("bad_args", "In background mode \"app\" must be one you named.");
            if (Apps.IsBlocked(app)) return Reply.Fail("blocked_app", "That app is on the block list.");
            var win = Apps.Windows().FirstOrDefault(x => x.Id == app);
            if (win == null) return Reply.Fail("app_not_found", "That app has no window.");
            var front = Machine.FrontApp();
            if (front != null && front.Pid == win.Pid) { EndPane(s.Pane, "background_target_front", false); return Reply.Fail("background_target_front", "The person is using that app."); }
            var r = Reply.Good("ok"); r.App = app;
            r.Result["background"] = true;
            r.Result["app"] = new Dictionary<string, object> { { "bundle_id", app } };
            if (focusOnly) { r.Result["focus_only"] = true; r.Result["focus"] = new Dictionary<string, object>(); return r; }
            var all = Rectangle.FromLTRB(-100000, -100000, 100000, 100000);
            var items = Uia.List(new[] { win.Window }, all, 150, 1500);
            int seq = Interlocked.Increment(ref behind);
            lock (gate) { s.Seq = seq; s.SeqAt = Clock(); s.Elements = items.ToArray(); s.BackgroundPid = win.Pid; s.Display = all; s.FrameW = s.FrameH = 1; }
            r.Result["window_title"] = Rules.Clip(Native.TitleOf(win.Window), 120);
            r.Result["frame"] = new Dictionary<string, object> { { "seq", seq } };
            r.Result["elements"] = items.Select((e, i) => new Dictionary<string, object> { { "id", i + 1 }, { "role", e.Role }, { "title", e.Title }, { "value", e.Value } }).ToArray();
            return r;
        }
        int behind = 1000000;

        Reply Watch(Session s, Dictionary<string, object> a)
        {
            double until = Clock() + Math.Max(1, Math.Min(20, Num(a, "timeout") ?? 8));
            var before = s.Thumb; bool changed = false;
            while (!changed && Clock() < until && Current(s)) { Thread.Sleep(150); var t = Machine.Thumb(Machine.FrontDisplay()); changed = t != null && Rules.Changed(before, t); }
            if (!Current(s)) return Reply.Fail("session_expired", "The session ended.").With(s, "L1");
            var r = Reply.Good(changed ? "ok" : "unchanged");
            return (Screen(s, r.Result, Edge(a), Bool(a, "elements") ?? true, true, Bool(a, "ocr") == true, before) ? r : Reply.Fail("no_frame", "The screen could not be captured.")).With(s, "L1");
        }

        // -- a step ----------------------------------------------------------------------------------------------------------------------------------------------
        Reply Do(Caller c, Session s, string tool, Dictionary<string, object> a)
        {
            lock (gate) if (waiting.Values.Any(x => x.State == State.Pending || x.State == State.Running)) return Reply.Fail("frozen", "Something is waiting for the person.").With(s, null);
            var st = new Step { Tool = tool, Edge = Edge(a), After = Bool(a, "after") != false, List = Bool(a, "elements") ?? s.Elements.Length > 0, Background = s.Background };
            bool pays = Bool(a, "pays") == true, commit = pays || Bool(a, "commit") == true;
            Hit hit = null, focus = null; Act act; string desc, app; Combo keys = null;
            Func<string, string, Reply> no = (code, msg) => { var x = Reply.Fail(code, msg).With(s, "L2F"); var t = hit ?? focus; x.App = st.App; if (t != null) { x.Role = t.Role; x.Title = Rules.Clip(t.Title, 60); } return x; };
            int? asked = (int?)Num(a, "seq");
            Func<string, string, Point?> point = (x, y) => { double? px = Num(a, x), py = Num(a, y); return px == null || py == null ? null : Rules.ToScreen(px.Value, py.Value, s.FrameW, s.FrameH, s.Display); };

            if (Pointed.Contains(tool) || tool == "press" || tool == "set_text")
            {
                string bad = Rules.SeqProblem(asked, s.Seq, s.SeqAt, Clock());
                if (bad != null) return no(bad, "Look at the screen again and use that seq.");
            }
            if (Pointed.Contains(tool))
            {
                st.At = point("x", "y");
                if (st.At == null) return no("bad_args", "\"x\" and \"y\" must be inside the frame.");
                if (Program.Ui.Covers(st.At.Value)) return no("would_hit_panel", "That point is on a ShellBot Computer window.");
                st.Button = Str(a, "button") == "right" ? "right" : "left";
                st.Count = Num(a, "count") >= 2 ? 2 : 1;
                st.Dy = (int)Math.Max(-100, Math.Min(100, Num(a, "dy") ?? 0)); st.Dx = (int)Math.Max(-100, Math.Min(100, Num(a, "dx") ?? 0));
                act = Act.Coordinate;
                hit = Machine.HitTest(st.At.Value);
                st.Arrival = hit; app = hit == null ? "" : hit.App;
                desc = tool == "click" ? (st.Count == 2 ? "double-click" : st.Button == "right" ? "right-click" : "click") : tool;
                if (tool == "drag")
                {
                    st.To = point("x2", "y2");
                    if (st.To == null) return no("bad_args", "\"x2\" and \"y2\" must be inside the frame.");
                    st.Drop = Machine.HitTest(st.To.Value);
                }
                if (hit != null) desc += " " + hit.Role + " \"" + string.Join(" / ", hit.Names.Where(n => n.Length > 0).ToArray()) + "\"";
            }
            else if (tool == "type" || tool == "key")
            {
                act = Act.Key;
                var front = Machine.FrontApp();
                app = front == null ? "" : front.Id;
                st.Front = front == null ? IntPtr.Zero : front.Window;
                focus = Machine.Focused(app);
                if (tool == "type")
                {
                    st.Text = (Str(a, "text") ?? "").Replace("\r\n", "\n").Replace('\r', '\n');
                    if (st.Text.Length == 0 || st.Text.Length > 2000 || !Rules.Typable(st.Text)) return no("bad_args", "\"text\" takes 1 to 2000 visible characters, Tab and line breaks only.");
                    if (Rules.TypesEnter(st.Text)) keys = Combo.Parse("enter");
                    if ((keys != null || st.Text.IndexOf(' ') >= 0) && focus != null && Rules.Pressable.Contains(focus.Role)) hit = focus;
                    desc = "type " + st.Text.Length + " characters";
                }
                else
                {
                    st.Keys = keys = Combo.Parse(Str(a, "keys"));
                    if (keys == null) return no("bad_args", "\"keys\" must be one key with optional modifiers, like ctrl+t or return.");
                    if (keys.Reserved) return no("bad_args", "That combination is kept for the person.");
                    if (keys.Presses && focus != null && Rules.Pressable.Contains(focus.Role)) hit = focus;
                    desc = "key " + Str(a, "keys").ToLowerInvariant();
                }
                st.Arrival = null;
                if (s.Seq == null) return no("not_visible", "Look at the screen first.");
                if (front == null || Machine.IsDesktop(front.Window)) return no("not_visible", "No window has the focus.");
                if (!s.Display.IntersectsWith(Native.Bounds(front.Window))) return no("not_visible", "The front window is not on the screen you looked at.");
            }
            else if (tool == "press" || tool == "set_text")
            {
                int n = (int)(Num(a, "element") ?? 0);
                if (n < 1 || n > s.Elements.Length) return no("bad_args", "\"element\" must be an id from your last look.");
                var e = st.Element = s.Elements[n - 1];
                act = Act.Element;
                app = Apps.IdOfWindow(e.Window);
                if (s.Background)
                {
                    if (e.Pid != s.BackgroundPid && Apps.PidOfWindow(e.Window) != s.BackgroundPid) return no("bad_args", "Look at that app again.");
                    var front = Machine.FrontApp();
                    if (front != null && front.Pid == s.BackgroundPid) { EndPane(s.Pane, "background_target_front", false); return no("background_target_front", "The person is using that app."); }
                }
                hit = Uia.Reread(e, true);
                if (hit == null) return no("screen_changed", "That element is gone.");
                hit.App = app;
                // a page may have turned it into something else since it was listed: both names count
                if (Rules.IsName(e.Title) && e.Title != hit.Title && !hit.Inner.Contains(e.Title)) hit.Inner.Add(e.Title);
                if (Apps.Kind(app) == Category.Browser && Rules.Continues(hit.Role, hit.Title)) hit.Consent = Rules.IsConsentPage(Uia.PageAddress(null, e));
                if (tool == "set_text")
                {
                    st.Text = Str(a, "text");
                    if (st.Text == null || st.Text.Length > 2000) return no("bad_args", "\"text\" must be at most 2000 characters.");
                    focus = hit;
                }
                desc = (tool == "press" ? "press " : "set the text of ") + e.Role + " \"" + e.Title + "\"";
            }
            else
            {
                app = Str(a, "app") ?? "";
                if (!Apps.IdPattern.IsMatch(app)) return no("bad_args", "\"app\" must be an app id such as notepad.exe.");
                app = st.App = Id(app);
                act = Act.Element;
                desc = "open " + app;
            }

            st.App = app; st.Hit = hit;
            string dropApp = st.Drop == null ? null : st.Drop.App;
            if (app.Length == 0 || (tool == "drag" && string.IsNullOrEmpty(dropApp))) return no("app_unknown", "Cannot tell which app this step would act on.");
            if (Apps.IsBlocked(app) || (dropApp != null && Apps.IsBlocked(dropApp))) return no("blocked_app", (Apps.IsBlocked(app) ? app : dropApp) + " is on the block list.");
            int pid = tool == "open" ? 0 : hit != null && hit.Pid != 0 ? hit.Pid : focus != null ? focus.Pid : 0;
            if (pid != 0 && Procs.AboveUs(pid)) return no("elevated_app", "That app runs as administrator; Windows drops input from ShellBot Computer there.");
            if (!s.Background && Hands.SincePerson < Rules.Quiet) return no("person_active", "The person is using the mouse or keyboard.");

            Category cat = Apps.Kind(app); Category? dropCat = dropApp == null ? (Category?)null : Apps.Kind(dropApp);
            if (s.FreeRun && (cat == Category.Finance || dropCat == Category.Finance)) return no("blocked_app", "While steps are not asked one by one, finance apps are not touched.");
            bool enter = keys != null && keys.Enter, webApp = pid != 0 && Apps.IsWebApp(pid);
            string typed = st.Text;
            var why = Rules.StepReasons(cat, hit, keys, dropCat, st.Drop, s.Verified);
            string unread = Rules.CannotRead(tool, cat, webApp, hit, st.Drop, dropCat == Category.Browser, keys, focus);
            bool closes = (tool == "click" || tool == "press") && Machine.Closes(hit, tool == "click" ? st.At : null);
            bool blind = (hit != null && hit.Unread) || (st.Drop != null && st.Drop.Unread);
            bool outside = s.FreeRun && s.Apps.Count > 0 && (!s.Apps.Contains(app) || (dropApp != null && !s.Apps.Contains(dropApp)));
            bool unmeasured = s.FreeRun && ((cat == Category.Browser && !Apps.PageNamesMeasured(app)) || (dropCat == Category.Browser && !Apps.PageNamesMeasured(dropApp)));
            bool deletes = tool == "key" && Rules.DeleteInList(cat, keys, focus);
            bool binned = st.Drop != null && st.Drop.Names.Any(Rules.DropDeletes);
            Action<bool, Ask> add = (yes, x) => { if (yes) why.Add(x); };
            add(commit, Ask.AiMarked); add(closes, Ask.CloseButton); add(binned, Ask.BinDrop); add(blind, Ask.Unread); add(unread.Length > 0, Ask.CannotRead);
            add(tool != "set_text" && Rules.EnterMaySend(cat, enter, tool == "type" ? typed : null, focus), Ask.WebSend);
            add(Rules.TypesPassword(tool == "key" ? keys : null, typed, focus), Ask.Password);
            add(Rules.RunsScriptUrl(cat, enter, typed, focus), Ask.ScriptUrl);
            add(Rules.LooksLikeSecret(typed), Ask.Secret); add(hit != null && hit.Consent, Ask.Consent); add(outside, Ask.Outside); add(unmeasured, Ask.BrowserUnmeasured);
            add(deletes, Ask.DeleteKey); add(Rules.ExplorerRuns(app, enter, focus), Ask.PowerTool); add(s.FreeRun && Rules.PaysField(cat, enter, focus), Ask.MoneyTitle);

            string role = hit == null ? "" : hit.Role;
            bool wouldAsk = Rules.TierOf(act, cat, dropCat, why.Any(x => Rules.AsksInAnyMode(x, role))) == Tier.L3;
            bool ask = s.FreeRun ? why.Count > 0 : wouldAsk;
            string trust = null;
            if (ask && s.FullTrust)
            {
                trust = Rules.Trusted(why, (hit == null ? new string[0] : hit.Names).Concat(st.Drop == null ? new string[0] : st.Drop.Names), pays);
                if (trust == "runs") { ask = false; trust = null; }
            }
            // what the person reads on the banner never repeats the text that is typed
            st.Intent = Rules.Clip(Str(a, "intent"), 120);
            if (!string.IsNullOrEmpty(typed) && typed.Trim().Length > 2 && st.Intent.IndexOf(typed.Trim(), StringComparison.OrdinalIgnoreCase) >= 0) st.Intent = "";
            string before = s.LastApp; s.LastApp = app;

            if (!ask)
            {
                var r = Reply.Good("done", new Dictionary<string, object> { { "done", true }, { "step", tool } });
                string bad = Perform(s, st, r.Result);
                if (bad != null) { var f = no(bad, "The step could not be done."); f.Result = st.Typed == null ? null : new Dictionary<string, object> { { "typed", st.Typed } }; return f; }
                if (s.FreeRun && wouldAsk) r.Result["auto"] = true;
                r.App = app; if (hit != null) { r.Role = hit.Role; r.Title = Rules.Clip(hit.Title, 60); }
                return r.With(s, act == Act.Coordinate ? "L2F" : "L2");
            }

            Waiting w;
            lock (gate)
            {
                if (!sessions.ContainsKey(s.Pane)) return no("session_expired", "The session ended.");
                w = new Waiting { Id = NewId("st-"), Kind = Kind.Step, Pane = c.Pane, SessionId = s.Id, Caller = c, Created = Clock(), Step = st, Trust = trust };
                waiting[w.Id] = w;
            }
            var lines = Texts.StepLines(desc, app, dropApp, typed, st.Intent, why, unread, s.FreeRun, trust, before);
            var picture = s.Background || Machine.Latest == null ? null : Machine.Crop(Machine.Latest, st.At ?? (st.Element == null ? (Point?)null : Middle(st.Element.Frame)), new Size(440, 180));
            Program.Ui.AskStep(w, lines, picture, answer => StepAnswered(s, w, answer));
            var o = Reply.Good("waiting_for_person", new Dictionary<string, object> { { "approval_id", w.Id } });
            if (trust != null) { o.Result["if_no_answer"] = trust == "money" ? "skipped" : "goes_on"; o.Result["seconds"] = Rules.TrustSeconds; }
            if (blind && unread.Length == 0) o.Result["unread"] = true;
            if (unread.Length > 0) o.Result[unread == "key" ? "page_key" : "no_name"] = true;
            o.Approval = w.Id; o.App = app; if (hit != null) { o.Role = hit.Role; o.Title = Rules.Clip(hit.Title, 60); }
            return o.With(s, "L3");
        }
        static Point Middle(Rectangle r) { return new Point(r.Left + r.Width / 2, r.Top + r.Height / 2); }

        /// `answer`: true allowed, false denied, null nobody answered in time (full trust only).
        void StepAnswered(Session s, Waiting w, bool? answer)
        {
            var log1 = new Reply { Approval = w.Id, Session = s.Id, App = w.Step.App, Role = w.Step.Hit == null ? null : w.Step.Hit.Role, Title = w.Step.Hit == null ? null : Rules.Clip(w.Step.Hit.Title, 60), Tier = "L3" };
            lock (gate)
            {
                if (w.State != State.Pending) return;
                w.Auto = answer == null && w.Trust == "goes_on";
                if (answer != true && !w.Auto)
                {
                    w.Unanswered = answer == null; w.State = State.Denied;
                    Monitor.PulseAll(gate);
                }
                else w.State = State.Running;
            }
            if (w.State == State.Denied) { log1.Status = w.Unanswered ? "skipped:no_answer" : "denied"; log.Record(w.Caller, "panel", log1); return; }
            var t = new Thread(() =>
            {
                string bad;
                var r = new Dictionary<string, object> { { "done", true }, { "step", w.Step.Tool } };
                try
                {
                    // the answered window goes from the screen, and the hand that pressed Allow comes to rest
                    Thread.Sleep(150);
                    for (double until = Hands.Now + 3; !w.Auto && Hands.SincePerson < 0.4 && Hands.Now < until; ) Thread.Sleep(50);
                    lock (acting)
                        bad = !Current(s) ? "session_expired"
                            : w.Auto && !s.Background && Hands.SincePerson < Rules.Quiet ? "person_active"
                            : w.Step.Front != IntPtr.Zero && Machine.FrontWindow() != w.Step.Front && !Machine.Raise(w.Step.Front) ? "screen_changed"
                            : Perform(s, w.Step, r);
                }
                catch (Exception e) { bad = "failed"; Program.Note(e); }
                log1.Ok = bad == null; log1.Status = (w.Auto ? "auto_allowed:" : "approved:") + (bad ?? "done");
                log.Record(w.Caller, "panel", log1);
                lock (gate)
                {
                    if (bad == null) w.Result["action"] = r;
                    else if (w.Step.Typed != null) w.Result["action"] = new Dictionary<string, object> { { "typed", w.Step.Typed } };
                    w.Error = bad; w.State = bad == null ? State.Done : State.Failed;
                    Monitor.PulseAll(gate);
                }
            }) { IsBackground = true };
            t.SetApartmentState(ApartmentState.MTA);
            t.Start();
        }

        /// Does the step and adds the screen after it. Null: done; else why not.
        string Perform(Session s, Step st, Dictionary<string, object> r)
        {
            if (!Current(s)) return "session_expired";
            Program.Ui.Step(st);
            var display = s.Background ? Rectangle.Empty : Machine.FrontDisplay();
            var before = s.Background ? null : Machine.Thumb(display);
            string bad = Act1(s, st);
            if (bad != null) return bad;
            if (st.Hit != null) r["hit"] = new Dictionary<string, object> { { "role", st.Hit.Role }, { "title", st.Hit.Title }, { "app", st.App } };
            if (st.Typed != null) { r["typed"] = st.Typed; r["via"] = st.Tool == "type" ? "keys" : "set_value"; }
            if (st.Tool == "open")
            {
                double until = Hands.Now + 8; AppInfo f = null;
                while (Hands.Now < until) { f = Machine.FrontApp(); if (f != null && f.Id == st.App) break; var w = Apps.Windows().FirstOrDefault(x => x.Id == st.App); if (w != null) Machine.Raise(w.Window); Thread.Sleep(150); }
                r["front"] = f != null && f.Id == st.App; r["front_app"] = f == null ? "" : f.Id;
            }
            if (!st.After) return null;
            if (s.Background)
            {
                Thread.Sleep(250);
                var o = LookBehind(s, st.App, false);
                if (o.Ok) foreach (var k in o.Result) r[k.Key] = k.Value; else r["after_unavailable"] = true;
                return null;
            }
            Machine.Settle(Machine.FrontDisplay());
            if (!Current(s) || !Screen(s, r, st.Edge, st.List, false, false, before)) r["after_unavailable"] = true;
            return null;
        }

        string Act1(Session s, Step st)
        {
            switch (st.Tool)
            {
                case "open": return Machine.Open(st.App);
                case "press": case "set_text":
                    var still = Uia.Reread(st.Element, true);
                    if (still == null || still.Role != st.Hit.Role || still.Title != st.Hit.Title) return "screen_changed";
                    IntPtr front = Native.GetForegroundWindow();
                    double at = Hands.Now;
                    string done = st.Tool == "press" ? Uia.Press(st.Element, s.Background) : Uia.SetText(st.Element, st.Text, s.Background, out st.Typed);
                    if (s.Background) Machine.KeepFront(front, st.Element.Pid, at);
                    return done;
                case "key": Hands.Chord(st.Keys); return null;
                case "type": return Type(s, st);
            }
            Point p = st.At.Value;
            if (!Hands.Glide(p)) return "person_active";
            // what is under the pointer must still be what was judged
            var now = Machine.HitTest(p);
            if (st.Arrival != null && !st.Arrival.Same(now)) return "screen_changed";
            if (Program.Ui.Covers(p)) return "would_hit_panel";
            if (!Current(s)) return "session_expired";
            bool right = st.Button == "right";
            if (st.Tool == "scroll") { Hands.Wheel(st.Dy, st.Dx); return null; }
            Program.Ui.Ripple(p);
            if (st.Tool == "click")
            {
                for (int i = 0; i < st.Count; i++) { if (i > 0) Thread.Sleep(60); Hands.Button(right, true); Thread.Sleep(25); Hands.Button(right, false); }
                return null;
            }
            Hands.Button(false, true);
            Thread.Sleep(120);
            bool moved = Hands.Glide(st.To.Value);
            Thread.Sleep(120);
            Hands.Button(false, false);
            return moved ? null : "person_active";
        }

        string Type(Session s, Step st)
        {
            if (Hands.ModifierHeld) return "person_active";
            bool secret; IntPtr front = Machine.FrontWindow();
            double start = Hands.Now;
            string before = Uia.FocusedText(out secret);
            IntPtr past = Hands.PastInputMethod();
            for (int i = 0; i < st.Text.Length; i++)
            {
                if (i > 0 && (st.Text[i - 1] == '\t' || st.Text[i - 1] == '\n')) past = Hands.PastInputMethod();       // the focus may have moved
                Hands.Character(st.Text[i], past);
                if (i % 12 != 11) continue;
                Thread.Sleep(15);
                if (!Current(s) || Machine.FrontWindow() != front || Hands.SincePerson < Hands.Now - start - 0.02) { st.Typed = "unsure"; return "typing_stopped"; }
            }
            st.Typed = "unsure";
            if (secret || before == null) return null;
            string want = Uia.Plain(st.Text), was = Uia.Plain(before);
            for (int i = 0; i < 6; i++)
            {
                Thread.Sleep(80);
                string now = Uia.FocusedText(out secret);
                if (now == null) return null;
                string n = Uia.Plain(now);
                if (n != was && n.Contains(want)) { st.Typed = "in_field"; return null; }
                if (i == 5 && n == was && want.Length > 0 && !was.Contains(want) && !Rules.TypesEnter(st.Text)) { st.Typed = "not_in_field"; return "not_typed"; }
            }
            return null;
        }
    }
}
