// ShellBotComputer.exe --selftest: every rule and the approval states, without a window, the mouse, or anyone's screen.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;

namespace ShellBotComputer
{
    static class SelfTest
    {
        static int ran, failed;
        static void Is(bool ok, string what) { ran++; if (!ok) { failed++; Say("FAIL " + what); } }
        static StreamWriter o;
        static void Say(string s) { o.WriteLine(s); }

        internal static int Run()
        {
            o = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
            foreach (var t in new Action[] { Keys, Titles, Reasons, Reading, Typing, Trust, Frames, Ids, Callers, Chain, Sessions, Limits, Ends })
                try { t(); } catch (Exception e) { failed++; Say("FAIL " + t.Method.Name + ": " + e); }
            try { if (Directory.Exists(scratch)) Directory.Delete(scratch, true); } catch (IOException) { }
            Say(failed == 0 ? "self-test: " + ran + " checks passed" : "self-test: " + failed + " of " + ran + " checks FAILED");
            return failed == 0 ? 0 : 1;
        }

        static Hit H(string role, string title, string app = "chrome.exe") { return new Hit { Role = role, Title = title, App = app, Pid = 1, Editable = role == "Edit" }; }
        static Combo K(string s) { return Combo.Parse(s); }
        static HashSet<Ask> R(Category c, Hit h, string keys = null) { return Rules.StepReasons(c, h, keys == null ? null : K(keys), null, null, true); }

        static void Keys()
        {
            Is(K("ctrl+shift+t").Ctrl && K("ctrl+shift+t").Shift && K("Ctrl+Shift+T").Vk == 'T', "combo");
            Is(K("cmd+c").Win && !K("cmd+c").Ctrl, "cmd is the Windows key, never Ctrl");
            Is(K("ctrl++").Shift && K("ctrl++").Vk == 0xBB, "plus");
            Is(K("a+b") == null && K("ctrl") == null && K("") == null && K("hyper+x") == null, "bad combos");
            Is(K("ctrl+alt+esc").Reserved && K("win+l").Reserved && !K("esc").Reserved, "reserved");
            foreach (var k in new[] { "win+r", "win+x", "cmd+c", "ctrl+shift+esc" }) Is(Rules.KeyReason(K(k), Category.General) == Ask.OtherKey, k + " asks");
            Is(Rules.KeyReason(K("ctrl+w"), Category.Browser) == Ask.CloseKey && Rules.KeyReason(K("alt+f4"), Category.General) == Ask.QuitKey, "closing keys");
            Is(Rules.KeyReason(K("enter"), Category.Communication) == Ask.SendKey && Rules.KeyReason(K("enter"), Category.General) == null && Rules.KeyReason(K("ctrl+enter"), Category.General) == Ask.SendKey, "enter");
            Is(Rules.KeyReason(K("shift+delete"), Category.FileManager) == Ask.OtherKey, "past the bin");
            Is(Rules.DeleteInList(Category.FileManager, K("delete"), H("ListItem", "a.txt")) && !Rules.DeleteInList(Category.FileManager, K("delete"), H("Edit", "name")), "delete in a list");
            Is(Rules.OpensDevTools(K("f12"), null, Category.Browser) && Rules.OpensDevTools(K("ctrl+shift+i"), null, Category.Browser) && !Rules.OpensDevTools(K("f12"), null, Category.General), "devtools");
            Is(Rules.PastesInBrowser(K("ctrl+v"), null, null, Category.Browser) && Rules.PastesInBrowser(K("shift+insert"), null, null, Category.Browser) && !Rules.PastesInBrowser(K("ctrl+v"), null, null, Category.General), "paste");
        }

        static void Titles()
        {
            foreach (var t in new[] { "Send", "送出訂單", "刪除", "Pay now", "Place a bid", "升級", "免費試用" }) Is(Rules.TitleIsCommit(t), t + " is important");
            foreach (var t in new[] { "Current page", "Forbidden words", "Open", "開啟", "" }) Is(!Rules.TitleIsCommit(t), t + " is not");
            Is(Rules.MoneyTitle("送出訂單") && Rules.MoneyTitle("Pay") && !Rules.MoneyTitle("Send") && !Rules.MoneyTitle("Delete"), "money words");
            Is(Rules.TitleGrants("Button", "Allow") && !Rules.TitleGrants("Text", "Allow") && Rules.TitleGrants("Hyperlink", "邀請成員"), "granting");
            Is(Rules.TitleMakesKey("Button", "Generate new token") && !Rules.TitleMakesKey("Button", "Keyboard") && !Rules.TitleMakesKey("ComboBox", "New token"), "making keys");
            Is(Rules.DropDeletes("資源回收筒") && Rules.DropDeletes("Recycle Bin") && !Rules.DropDeletes("Documents"), "recycle bin");
            Is(Rules.TitleCloses("關閉") && Rules.TitleCloses("解除安裝") && !Rules.TitleCloses("開新視窗"), "closing");
        }

        static void Reasons()
        {
            Is(R(Category.Browser, H("Button", "Next")).Count == 0, "a plain button has no reason");
            Is(R(Category.Browser, H("Button", "Send")).SetEquals(new[] { Ask.SendTitle }), "send");
            Is(R(Category.Browser, H("Button", "Delete account permanently")).Contains(Ask.Permanent), "permanent");
            Is(R(Category.PowerTool, H("Button", "Next")).Contains(Ask.PowerTool), "terminal");
            var inner = H("Hyperlink", "repo"); inner.Inner.Add("Delete");
            Is(R(Category.General, inner).Contains(Ask.DeleteTitle), "an inner name counts");
            Is(Rules.StepReasons(Category.General, H("Button", "Next"), null, null, null, false).SetEquals(new[] { Ask.Unverified }), "an unverified AI always asks");
            Is(Rules.TierOf(Act.Coordinate, Category.General, null, false) == Tier.L2F && Rules.TierOf(Act.Element, Category.Browser, null, false) == Tier.L3 && Rules.TierOf(Act.Read, Category.Browser, null, true) == Tier.L1, "tiers");
            Is(Rules.TierOf(Act.Coordinate, Category.General, Category.FileManager, false) == Tier.L3, "a drag into Explorer");
            Is(!Rules.AsksInAnyMode(Ask.CloseTitle, "Button") && Rules.AsksInAnyMode(Ask.CloseTitle, "MenuItem") && Rules.AsksInAnyMode(Ask.SendTitle, "Button"), "asked in any mode");
        }

        static void Reading()
        {
            Is(Rules.CannotRead("click", Category.Browser, false, H("Pane", "Page title"), null, false, null, null) == "name", "a page's frame names nothing");
            Is(Rules.CannotRead("click", Category.Browser, false, H("Button", "×"), null, false, null, null) == "name", "a glyph is no name");
            Is(Rules.CannotRead("click", Category.Browser, false, H("Button", "Next"), null, false, null, null) == "", "a named button");
            Is(Rules.CannotRead("click", Category.General, true, H("Button", "Next"), null, false, null, null) == "app", "an Electron app");
            Is(Rules.CannotRead("key", Category.Browser, false, null, null, false, K("e"), H("ListItem", "mail")) == "key", "a page's own shortcut");
            Is(Rules.CannotRead("key", Category.Browser, false, null, null, false, K("e"), H("Edit", "Search")) == "", "text");
            Is(Rules.CannotRead("key", Category.Browser, false, null, null, false, K("ctrl+l"), null) == "", "the address bar key only moves");
            Is(Rules.CannotRead("type", Category.Browser, false, null, null, false, null, null) == "focus", "no focus");
            Is(Rules.CannotRead("scroll", Category.Browser, false, null, null, false, null, null) == "", "scrolling");
        }

        static void Typing()
        {
            var box = H("Edit", "Search"); var area = H("Edit", "Body"); area.Multiline = true;
            Is(!Rules.EnterMaySend(Category.Browser, true, null, box) && Rules.EnterMaySend(Category.Browser, true, null, area) && Rules.EnterMaySend(Category.Browser, true, null, null), "enter in a page");
            Is(Rules.EnterMaySend(Category.Browser, true, null, H("Edit", "Reply to Ann")) && Rules.EnterMaySend(Category.Browser, false, "a\nb", box) && !Rules.EnterMaySend(Category.General, true, null, null), "enter may send");
            Is(!Rules.GoesOnAfterBreak("a\n") && Rules.GoesOnAfterBreak("a\nb") && Rules.TypesOnward("a\tb"), "text after a break");
            Is(Rules.HasInputMethod(0x4040404) && Rules.HasInputMethod(0x4110411) && Rules.HasInputMethod(unchecked((int)0xE0080804)) && !Rules.HasInputMethod(0x4090409), "layouts with an input method");
            Is(Rules.Typable("你好 abc\n\t") && !Rules.Typable("a\u001b") && !Rules.Typable("\u007f"), "typable");
            Is(Rules.LooksLikeSecret("ghp_" + new string('a', 36)) && Rules.LooksLikeSecret("sk-ant-" + new string('b', 20)) && !Rules.LooksLikeSecret("task-force risk-averse people"), "secrets");
            var pw = H("Edit", "Password"); pw.Password = true;
            Is(Rules.TypesPassword(null, "x", pw) && Rules.TypesPassword(K("a"), null, pw) && !Rules.TypesPassword(K("tab"), null, pw), "password");
            Is(Rules.RunsScriptUrl(Category.Browser, false, " java script:alert(1)".Replace(" ", ""), box) && !Rules.RunsScriptUrl(Category.Browser, false, "https://a.b", box), "script address");
            Is(Rules.ExplorerRuns("explorer.exe", true, H("Edit", "Address", "explorer.exe")) && !Rules.ExplorerRuns("explorer.exe", true, H("ListItem", "a", "explorer.exe")), "Explorer's address bar runs commands");
            Is(Rules.PaysField(Category.Browser, true, H("Edit", "Card number")) && !Rules.PaysField(Category.Browser, true, box), "card field");
            Is(Rules.IsConsentPage("https://accounts.google.com/o/oauth2") && !Rules.IsConsentPage("https://accounts.google.com.evil.io/") && !Rules.IsConsentPage("http://accounts.google.com/"), "consent page");
        }

        static void Trust()
        {
            Func<string, Ask[], bool, string> t = (n, a, p) => Rules.Trusted(new HashSet<Ask>(a), new[] { n }, p);
            Is(t("Send", new[] { Ask.SendTitle }, false) == "runs" && t("Delete", new[] { Ask.DeleteTitle }, false) == "goes_on" && t("Pay", new[] { Ask.MoneyTitle }, false) == "money", "full trust");
            Is(t("Next", new[] { Ask.AiMarked }, true) == "money" && t("Next", new Ask[0], false) == "goes_on" && t("送出訂單", new[] { Ask.SendTitle }, false) == "money", "full trust, money");
        }

        static void Frames()
        {
            var d = new Rectangle(1920, 0, 2560, 1440);
            Is(Rules.ToScreen(640, 360, 1280, 720, d) == new Point(3200, 720) && Rules.ToScreen(1280, 0, 1280, 720, d) == null && Rules.ToScreen(-1, 0, 1280, 720, d) == null, "frame to screen");
            Is(Rules.ToFrame(new Rectangle(1920, 0, 256, 144), 1280, 720, d) == new Rectangle(0, 0, 128, 72), "screen to frame");
            Is(Rules.SeqProblem(3, null, 0, 1) == "no_frame" && Rules.SeqProblem(2, 3, 0, 1) == "stale_frame" && Rules.SeqProblem(3, 3, 0, 20) == "stale_frame" && Rules.SeqProblem(3, 3, 0, 5) == null, "seq");
            var a = new byte[1000]; var b = new byte[1000]; for (int i = 0; i < 10; i++) b[i] = 200;
            Is(!Rules.Changed(a, b) && Rules.Changed(a, Enumerable.Repeat((byte)50, 1000).ToArray()) && Rules.Changed(null, b), "changed");
        }

        static void Ids()
        {
            Is(Apps.MakeId("Notepad.EXE") == "notepad.exe" && Apps.MakeId("Ledger Live.exe") == "ledger-live.exe" && Apps.IdPattern.IsMatch(Apps.MakeId("微信 (1).exe")), "ids");
            Is(Apps.IsBlocked("") && Apps.IsBlocked("shellbot") && Apps.IsBlocked("systemsettings.exe") && Apps.IsBlocked("teamviewer_desktop.exe") && Apps.IsBlocked("1password.exe") && !Apps.IsBlocked("notepad.exe"), "blocked");
            Is(Apps.Kind("chrome.exe") == Category.Browser && Apps.Kind("explorer.exe") == Category.FileManager && Apps.Kind("windowsterminal.exe") == Category.PowerTool && Apps.Kind("line.exe") == Category.Communication
                && Apps.Kind(Apps.RunBox) == Category.PowerTool && Apps.Kind("notepad.exe") == Category.General && Apps.Kind("ledger-live.exe") == Category.Finance, "kinds");
            Is(Broker.Id("Notepad") == "notepad.exe" && Broker.Id("windows-taskbar") == "windows-taskbar", "id as asked");
        }

        static void Callers()
        {
            string root = Procs.Root;
            try
            {
                Procs.Root = @"C:\Apps\sb";
                Is(Procs.RunsMain("\"C:\\py\\pythonw.exe\" C:\\Apps\\sb\\main.py") && Procs.RunsMain("python.exe -X utf8 \"c:\\apps\\SB\\main.py\" --x") == false && Procs.RunsMain("C:\\py\\pythonw.exe -E C:\\Apps\\sb\\main.py"), "ShellBot's own main.py");
                Is(!Procs.RunsMain("python.exe C:\\evil\\main.py") && !Procs.RunsMain("python.exe tool.py C:\\Apps\\sb\\main.py") && !Procs.RunsMain(""), "another main.py");
            }
            finally { Procs.Root = root; }
            var me = Caller.Identify(Program.Pid);
            Is(me != null && me.Kind != "app", "this program is not ShellBot");
        }

        static void Chain()
        {
            string dir = Path.Combine(Path.GetTempPath(), "sbc-" + Guid.NewGuid().ToString("N"));
            try
            {
                new Audit(dir).Record(null, "look", Reply.Good("ok")); new Audit(dir).Record(null, "click", Reply.Fail("denied", "x"));
                var lines = File.ReadAllLines(Directory.GetFiles(dir)[0]);
                Is(lines.Length == 2 && lines[0].Contains(Audit.Genesis) && lines[1].Contains(Audit.Hash(lines[0])) && lines[1].Contains("refused:denied"), "the log is a chain");
            }
            finally { Directory.Delete(dir, true); }
        }

        // -- the approval states, with a clock that is set by hand ------------------------------------------------------------------
        static double clock;
        static readonly string scratch = Path.Combine(Path.GetTempPath(), "sbc-selftest-" + Guid.NewGuid().ToString("N"));
        static Broker New()
        {
            clock = 1000;
            var b = new Broker(new Audit(Path.Combine(scratch, Guid.NewGuid().ToString("N")))) { StopKeyOk = true, Clock = () => clock };
            Program.Broker = b; if (Program.Ui == null) Program.Ui = new Ui();       // no message loop here: no window ever opens
            return b;
        }
        static Caller Tab(string pane = "1:2:3", string ai = "claude", bool verified = true) { return new Caller { Kind = "in_tab", Pane = pane, Ai = ai, Verified = verified, ShellBotPid = 1 }; }
        static Dictionary<string, object> A(params object[] kv) { var d = new Dictionary<string, object>(); for (int i = 0; i < kv.Length; i += 2) d[(string)kv[i]] = kv[i + 1]; return d; }
        static Dictionary<string, Waiting> Open(Broker b) { return (Dictionary<string, Waiting>)typeof(Broker).GetField("waiting", System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Instance).GetValue(b); }
        static string Ask1(Broker b, Caller c, params object[] kv) { var r = b.Handle(c, "session_request", A(kv)); return r.Ok ? (string)r.Result["approval_id"] : r.Status; }

        static void Sessions()
        {
            var b = New(); var c = Tab();
            Is(b.Handle(new Caller(), "session_request", A("apps", new object[] { "notepad.exe" })).Status == "not_in_tab" && b.Handle(null, "status", A()).Status == "no_peer", "only from a tab");
            Is(b.Handle(Tab(ai: "unknown"), "session_request", A("apps", new object[] { "notepad.exe" })).Status == "unknown_ai", "unknown program");
            Is(b.Handle(c, "look", A()).Status == "no_session" && b.Handle(c, "voice", A("action", "stop")).Status == "not_from_a_tab", "before a session");
            Is(Ask1(b, c) == "bad_args" && Ask1(b, c, "apps", new object[] { "bad id" }) == "bad_args" && Ask1(b, c, "apps", new object[] { "regedit.exe" }) == "blocked_app", "bad requests");
            string id = Ask1(b, c, "apps", new object[] { "notepad.exe" }, "live", true);
            Is(id.StartsWith("a-") && Ask1(b, Tab("9:9:9"), "live", true) == "busy" && b.Handle(Tab("9:9:9"), "wait", A("approval_id", id)).Status == "not_your_approval", "one at a time");
            b.Answered(Open(b)[id], new Answer { Allow = true, Live = true, FreeRun = true, FullTrust = true, Minutes = 60 });
            var r = b.Handle(c, "wait", A("approval_id", id)); var s = (Dictionary<string, object>)r.Result["session"];
            Is(r.Status == "approved" && true.Equals(s["live"]) && true.Equals(s["free_run"]) && true.Equals(s["full_trust"]) && 3600.Equals(s["seconds_left"]), "allowed for an hour");
            Is(b.Handle(Tab(ai: "codex"), "look", A()).Status == "ai_mismatch", "the session is one AI's");
            Is(b.Handle(c, "click", A("x", 1, "y", 1, "seq", 1)).Status == "no_frame", "look first");
            Is(b.Handle(c, "key", A("keys", "ctrl+alt+esc")).Status == "bad_args", "the stop key is the person's");
            clock += 3601; Is(b.Handle(c, "look", A()).Status == "no_session", "time is up");
            var p = Tab("4:5:6", "pi", false);
            id = Ask1(b, p, "live", true); b.Answered(Open(b)[id], new Answer { Allow = true, Live = true, FreeRun = true, FullTrust = true, Minutes = 60 });
            s = (Dictionary<string, object>)b.Handle(p, "wait", A("approval_id", id)).Result["session"];
            Is(false.Equals(s["free_run"]) && false.Equals(s["full_trust"]) && 900.Equals(s["seconds_left"]), "an unverified AI is always asked");
            id = Ask1(b, c, "apps", new object[] { "notepad.exe" }); b.Answered(Open(b)[id], new Answer { Allow = true, Live = true });
            Is(b.Handle(c, "look", A()).Status == "not_live", "not live unless it asked");
        }

        static void Limits()
        {
            var b = New(); var c = Tab();
            string id = Ask1(b, c, "live", true);
            b.Answered(Open(b)[id], null);
            Is(b.Handle(c, "wait", A("approval_id", id)).Status == "denied" && Ask1(b, c, "live", true) == "cooldown", "a no rests five minutes");
            foreach (var t in new[] { "7:7:7", "8:8:8" }) { id = Ask1(b, Tab(t), "live", true); b.Answered(Open(b)[id], new Answer()); }
            Is(Ask1(b, Tab("6:6:6"), "live", true) == "locked_out", "three times no locks");
            clock += 1801; Is(Ask1(b, Tab("6:6:6"), "live", true).StartsWith("a-"), "the lock ends");
            b = New();
            for (int i = 0; i < 10; i++) { id = Ask1(b, c, "live", true); b.Answered(Open(b)[id], new Answer { Allow = true }); }
            Is(Ask1(b, c, "live", true) == "rate_limited", "ten an hour");
            b = New(); id = Ask1(b, c, "live", true); clock += 301;
            Is(b.Handle(c, "wait", A("approval_id", id)).Status == "expired" && b.Handle(c, "wait", A("approval_id", "a-x")).Status == "unknown_approval", "nobody answered");
        }

        static void Ends()
        {
            var b = New(); var c = Tab();
            string id = Ask1(b, c, "live", true); b.Handle(c, "stop", A());
            var r = b.Handle(c, "wait", A("approval_id", id));
            Is(r.Status == "expired" && true.Equals(r.Result["cancelled"]), "the AI's own stop is no denial");
            id = Ask1(b, c, "live", true); b.StopAll("stop_key"); r = b.Handle(c, "wait", A("approval_id", id));
            Is(r.Status == "denied" && true.Equals(r.Result["stopped"]), "the stop key is");
            id = Ask1(b, c, "live", true); b.Answered(Open(b)[id], new Answer { Allow = true, Live = true });
            r = b.Handle(c, "ask_human", A("reason", "log in")); string h = (string)r.Result["handoff_id"];
            Is(b.Handle(c, "look", A()).Status == "frozen" && b.Handle(c, "ask_human", A("reason", "x")).Status == "handoff_open" && Ask1(b, c, "live", true) == "handoff_open", "a hand-over freezes the tab");
            Is(b.StopAll("voice_stop") == 1, "stopped by voice"); r = b.Handle(c, "wait", A("handoff_id", h));
            Is(r.Status == "denied" && true.Equals(r.Result["handoff_over"]) && b.Handle(c, "look", A()).Status == "no_session", "not handed back");
            r = b.Handle(new Caller { Kind = "app" }, "voice", A("action", "state"));
            Is("voice_stop".Equals(r.Result["end_reason"]) && 0.Equals(r.Result["sessions"]), "voice state");
            b.StopKeyOk = false; Is(Ask1(b, c, "live", true) == "stop_key_unavailable", "no stop key, no session");
        }
    }
}
