// What a step is, and whether the person is asked first. The rules of the macOS helper (LiveAsk.swift, Policy.swift, LiveWeb.swift) in
// Windows terms: UI Automation roles, Windows keys, program names. The words themselves are generated (Words.cs).
// Nothing here touches the machine, so SelfTest can run every rule.
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace ShellBotComputer
{
    enum Tier { L0, L1, L2, L2F, L3 }
    enum Act { Read, Element, Key, Coordinate }
    enum Category { General, Communication, Browser, Finance, FileManager, PowerTool }

    /// What is under a point, focused, or listed: what the rules judge a step by.
    sealed class Hit
    {
        internal string Role = "", Title = "", App = "", ValueHead = "";
        internal int Pid;
        internal bool Password, Editable, Search, Multiline, Unread, Consent, CloseButton;
        /// Other names under the control's own, which its own name must not hide (an icon "Delete" in a link "repo").
        internal List<string> Inner = new List<string>();
        internal IEnumerable<string> Names { get { yield return Title; foreach (var i in Inner) yield return i; } }
        internal bool Same(Hit o) { return o != null && Role == o.Role && Title == o.Title && App == o.App; }
        internal bool TextEntry { get { return Role == "Edit" || Role == "ComboBox" || (Role == "Document" && Editable); } }
    }

    /// Why a step asks while steps are not asked one by one.
    enum Ask
    {
        PowerTool, SendTitle, DeleteTitle, PublishTitle, SharesTitle, CloseTitle, MoneyTitle, MixedTitle, ClosingOther, Permanent, GrantTitle,
        MakesKey, DevTools, Paste, SendKey, DeleteKey, CloseKey, QuitKey, OtherKey, MailSend,
        AiMarked, Unverified, CloseButton, BinDrop, Unread, WebSend, Password, ScriptUrl, Secret, Consent, Outside, BrowserUnmeasured, CannotRead
    }

    /// One key with modifiers.
    sealed class Combo
    {
        internal bool Ctrl, Alt, Shift, Win;
        internal ushort Vk;
        internal bool Plain { get { return !Ctrl && !Alt && !Shift && !Win; } }

        static readonly Dictionary<string, ushort> Named = Build();
        static Dictionary<string, ushort> Build()
        {
            var d = new Dictionary<string, ushort> {
                {"return",0x0D},{"enter",0x0D},{"tab",0x09},{"space",0x20},{"backspace",0x08},{"delete",0x2E},{"del",0x2E},{"forwarddelete",0x2E},
                {"esc",0x1B},{"escape",0x1B},{"left",0x25},{"up",0x26},{"right",0x27},{"down",0x28},{"home",0x24},{"end",0x23},
                {"pageup",0x21},{"pagedown",0x22},{"insert",0x2D},{"apps",0x5D},{"menu",0x5D},
                {"-",0xBD},{"=",0xBB},{"[",0xDB},{"]",0xDD},{";",0xBA},{"'",0xDE},{",",0xBC},{".",0xBE},{"/",0xBF},{"\\",0xDC},{"`",0xC0} };
            for (char c = 'a'; c <= 'z'; c++) d[c.ToString()] = (ushort)char.ToUpperInvariant(c);
            for (char c = '0'; c <= '9'; c++) d[c.ToString()] = c;
            for (int i = 1; i <= 12; i++) d["f" + i] = (ushort)(0x6F + i);
            return d;
        }

        /// "ctrl+shift+t"; null when the key is unknown or missing. "cmd" and "meta" are the Windows key, never Ctrl.
        internal static Combo Parse(string text)
        {
            if (string.IsNullOrEmpty(text) || text.Length > 40) return null;
            var c = new Combo();
            var parts = text.ToLowerInvariant().Split('+').Select(p => p.Trim()).ToArray();
            bool have = false;
            for (int i = 0; i < parts.Length; i++)
            {
                string p = parts[i];
                if (p.Length == 0) { if (i == parts.Length - 1 && i > 0 && !have) { c.Vk = 0xBB; c.Shift = true; have = true; } continue; }
                switch (p)
                {
                    case "ctrl": case "control": c.Ctrl = true; break;
                    case "alt": case "option": case "opt": c.Alt = true; break;
                    case "shift": c.Shift = true; break;
                    case "win": case "windows": case "cmd": case "command": case "meta": case "super": c.Win = true; break;
                    default:
                        ushort vk;
                        if (have || !Named.TryGetValue(p, out vk)) return null;
                        c.Vk = vk; have = true; break;
                }
            }
            return have ? c : null;
        }

        internal bool Is(ushort vk, bool ctrl = false, bool shift = false, bool alt = false)
        { return Vk == vk && Ctrl == ctrl && Shift == shift && Alt == alt && !Win; }
        internal bool Enter { get { return Vk == 0x0D; } }
        internal bool Presses { get { return Vk == 0x0D || Vk == 0x20; } }
        internal bool Deletes { get { return Vk == 0x2E || Vk == 0x08; } }
        /// The helper's own stop key, and what Windows keeps for itself: never sent.
        internal bool Reserved { get { return (Ctrl && Alt && (Vk == 0x1B || Vk == 0x2E)) || (Win && Vk == 'L'); } }
        /// Closes a window, a tab or a program.
        internal bool Closes { get { return (Alt && Vk == 0x73) || (Ctrl && (Vk == 'W' || Vk == 0x73 || Vk == 'Q')); } }
    }

    static class Rules
    {
        // -- words Windows uses that the shared lists do not have ----------------------------------
        static readonly string[] BinWords = { "recycle bin", "資源回收筒", "回收站", "ごみ箱" };
        static readonly string[] ClosingHere = { "exit", "結束工作", "end task", "解除安裝", "卸载", "還原", "shut down", "sign out", "recycle", "アンインストール" };
        static readonly string[] DevToolsHere = { "devtools", "開發人員工具", "開發者工具" };

        internal static bool Has(string title, params string[][] lists)
        {
            if (string.IsNullOrEmpty(title)) return false;
            string t = title.ToLowerInvariant();
            return lists.Any(l => l.Any(w => t.Contains(w)));
        }
        static HashSet<string> WordSet(string title)
        { return new HashSet<string>(Regex.Split((title ?? "").ToLowerInvariant(), "[^a-z0-9]+").Where(w => w.Length > 0)); }
        static bool HasWord(string title, string[] words) { return WordSet(title).Overlaps(words); }

        internal static bool WholeWord(string title) { return HasWord(title, Words.CommitWhole); }
        internal static bool TitleIsCommit(string title) { return Has(title, Words.Commit) || WholeWord(title); }
        internal static bool EndsAccount(string title) { return Has(title, Words.Account); }
        internal static bool TitleCloses(string title) { return Has(title, Words.Closing, ClosingHere, BinWords); }
        /// The important words that are neither "send" nor "delete": they move money.
        internal static bool MoneyTitle(string title)
        {
            if (WholeWord(title) || Has(title, Words.MoreMoney)) return true;
            string t = (title ?? "").ToLowerInvariant();
            return Words.Commit.Any(w => t.Contains(w) && !Words.Send.Contains(w) && !Words.Delete.Contains(w));
        }

        // -- roles -----------------------------------------------------------------------------------
        internal static readonly HashSet<string> Pressable = new HashSet<string> { "Button", "MenuItem", "Hyperlink", "SplitButton", "RadioButton", "CheckBox", "TabItem" };
        static readonly HashSet<string> Frames = new HashSet<string> { "", "Window", "Pane", "Group", "Document", "Custom", "ToolBar", "TitleBar", "Image", "List", "Tree", "Table", "DataGrid" };
        internal static bool IsButton(string role) { return role == "Button" || role == "SplitButton"; }

        internal static bool TitleGrants(string role, string title)
        { return Has(title, Words.Granting) || (IsButton(role) && (HasWord(title, Words.Consent) || Has(title, Words.ConsentCjk))); }
        internal static bool TitleShares(string role, string title)
        { return (IsButton(role) || role == "MenuItem") && (HasWord(title, Words.Sharing) || Has(title, Words.SharingPhrases)); }
        internal static bool TitleMakesKey(string role, string title)
        { return role != "ComboBox" && (HasWord(title, Words.Making) || Has(title, Words.MakingCjk)) && (HasWord(title, Words.KeyThing) || Has(title, Words.KeyThingCjk)); }
        internal static bool Continues(string role, string title)
        { return Pressable.Contains(role) && (HasWord(title, Words.Continue) || Has(title, Words.ContinueCjk)); }
        internal static bool DropDeletes(string title) { return Has(title, BinWords) || Has(title, new[] { "trash", "垃圾桶" }); }

        // -- keys ------------------------------------------------------------------------------------
        /// A key that asks by itself: the reason, or null.
        internal static Ask? KeyReason(Combo k, Category cat)
        {
            if (k == null) return null;
            if (k.Win) return Ask.OtherKey;                                   // Win+R, Win+X ...: Windows itself, not the app
            if (k.Ctrl && k.Shift && k.Vk == 0x1B) return Ask.OtherKey;       // Task Manager
            if (k.Enter && (k.Ctrl || cat == Category.Communication)) return k.Alt ? Ask.OtherKey : Ask.SendKey;
            if (cat == Category.Communication && k.Alt && k.Vk == 'S') return Ask.MailSend;
            if (k.Closes) return k.Alt || k.Vk == 'Q' ? Ask.QuitKey : k.Shift ? Ask.OtherKey : Ask.CloseKey;
            if (k.Vk == 0x2E && (k.Shift || k.Ctrl)) return cat == Category.General ? (Ask?)null : Ask.OtherKey;   // past the Recycle Bin; browsing data
            return null;
        }

        internal static bool OpensDevTools(Combo k, string title, Category cat)
        {
            if (cat != Category.Browser) return false;
            if (Has(title, Words.DevTools, DevToolsHere) || new[] { "inspect", "檢查", "检查", "検証" }.Contains((title ?? "").Trim().ToLowerInvariant())) return true;
            if (k == null) return false;
            return k.Vk == 0x7B || (k.Ctrl && k.Shift && (k.Vk == 'I' || k.Vk == 'J' || k.Vk == 'C' || k.Vk == 'K' || k.Vk == 'E'));
        }

        internal static bool PastesInBrowser(Combo k, string role, string title, Category cat)
        {
            if (cat != Category.Browser) return false;
            if (role == "MenuItem" && (WordSet(title).Contains("paste") || Has(title, new[] { "貼上", "粘贴", "ペースト", "貼り付け" }))) return true;
            return k != null && ((k.Ctrl && k.Vk == 'V') || (k.Shift && k.Vk == 0x2D));
        }

        /// Keys that look or move and change nothing, wherever they go.
        internal static bool OnlyMoves(Combo k, bool browser)
        {
            if (k == null || k.Win || k.Alt) return false;
            if (k.Vk == 0x1B) return k.Plain;
            if (k.Vk >= 0x21 && k.Vk <= 0x28) return !k.Ctrl;
            if (k.Is((ushort)'C', ctrl: true)) return true;
            if (!browser) return false;
            if (k.Vk == 0x09) return k.Ctrl;
            return k.Ctrl && !k.Shift && ("LTRFA0123456789".IndexOf((char)k.Vk) >= 0 || k.Vk == 0xBB || k.Vk == 0xBD);
        }

        // -- the reasons of a step ----------------------------------------------------------------------
        internal static HashSet<Ask> TitleReasons(string role, string t, Category cat)
        {
            var r = new HashSet<Ask>();
            if (string.IsNullOrEmpty(t)) return r;
            if (TitleIsCommit(t))
            {
                if (Has(t, Words.Send)) r.Add(Ask.SendTitle);
                if (Has(t, Words.Delete)) r.Add(Ask.DeleteTitle);
                if (MoneyTitle(t) || r.Count == 0) r.Add(Ask.MoneyTitle);
            }
            if (TitleCloses(t))
            {
                string rest = t.ToLowerInvariant();
                foreach (var w in Words.Close.Concat(Words.Delete)) rest = rest.Replace(w, " ");
                if (Has(rest, Words.Closing, ClosingHere, BinWords)) r.Add(Ask.ClosingOther);
                else if (Has(t, Words.Close)) r.Add(Ask.CloseTitle);
                else if (Has(t, Words.Delete)) r.Add(Ask.DeleteTitle);
                else r.Add(Ask.ClosingOther);
            }
            if (TitleGrants(role, t))
            {
                bool consent = IsButton(role) && (HasWord(t, Words.Consent) || Has(t, Words.ConsentCjk));
                r.Add(consent || Has(t, Words.Granting.Where(w => !Words.Publish.Contains(w)).ToArray()) ? Ask.GrantTitle : Ask.PublishTitle);
            }
            if (TitleShares(role, t)) r.Add(Ask.SharesTitle);
            if (TitleMakesKey(role, t)) r.Add(Ask.MakesKey);
            if (OpensDevTools(null, t, cat)) r.Add(Ask.DevTools);
            if (PastesInBrowser(null, role, t, cat)) r.Add(Ask.Paste);
            if (EndsAccount(t) || (r.Count > 0 && Has(t, Words.Permanent))) r.Add(Ask.Permanent);
            return r;
        }

        internal static HashSet<Ask> StepReasons(Category cat, Hit hit, Combo keys, Category? dropCat, Hit drop, bool verified)
        {
            var r = new HashSet<Ask>();
            if (!verified) r.Add(Ask.Unverified);
            if (cat == Category.PowerTool || dropCat == Category.PowerTool) r.Add(Ask.PowerTool);
            if (hit != null) foreach (var n in hit.Names) r.UnionWith(TitleReasons(hit.Role, n, cat));
            if (drop != null) foreach (var n in drop.Names) r.UnionWith(TitleReasons(drop.Role, n, dropCat ?? cat));
            var kr = KeyReason(keys, cat);
            if (kr.HasValue) r.Add(kr.Value);
            if (OpensDevTools(keys, null, cat)) r.Add(Ask.DevTools);
            if (PastesInBrowser(keys, null, null, cat)) r.Add(Ask.Paste);
            return r;
        }

        /// While steps are asked one by one, a general app's plain "Close", "Publish" or "Clear" button runs, as on the Mac; a menu item that closes
        /// or deletes asks. In a free run every reason asks.
        internal static bool AsksInAnyMode(Ask a, string role)
        {
            switch (a)
            {
                case Ask.CloseTitle: case Ask.ClosingOther: return role == "MenuItem";
                case Ask.PublishTitle: case Ask.SharesTitle: case Ask.GrantTitle: case Ask.MakesKey: case Ask.CloseKey: case Ask.DevTools: case Ask.Paste: return false;
                default: return true;
            }
        }

        /// The tier while steps are asked: the kind of app asks at every step, and any reason asks in every app.
        internal static Tier TierOf(Act act, Category cat, Category? dropCat, bool anyReason)
        {
            if (act == Act.Read) return Tier.L1;
            if (anyReason || cat != Category.General || (dropCat ?? Category.General) != Category.General) return Tier.L3;
            return act == Act.Coordinate ? Tier.L2F : Tier.L2;
        }

        // -- where text and keys go -----------------------------------------------------------------------
        internal static bool IsBreak(char c) { return c == 0x03 || (c >= 0x0A && c <= 0x0D) || c == 0x85 || c == 0x2028 || c == 0x2029; }
        /// A keyboard layout handle of a language typed with an input method: Chinese, Japanese, Korean.
        internal static bool HasInputMethod(long layout) { long primary = layout & 0x3FF; return primary == 0x04 || primary == 0x11 || primary == 0x12; }
        internal static bool TypesEnter(string t) { return t.Any(IsBreak); }
        internal static bool Typable(string t) { return !t.Any(c => (c < 0x20 && c != 9 && c != 10 && c != 13) || (c >= 0x7F && c <= 0x9F)); }
        internal static bool GoesOnAfterBreak(string t)
        {
            string s = t.EndsWith("\r\n") ? t.Substring(0, t.Length - 1) : t;
            return s.Length > 0 && s.Substring(0, s.Length - 1).Any(IsBreak);
        }
        internal static bool TypesOnward(string t) { return t.IndexOf('\t') >= 0 || GoesOnAfterBreak(t); }

        /// Enter in a web page may send what was typed, unless the focus is a one-line field or a control whose own name decides.
        internal static bool EnterMaySend(Category cat, bool enter, string typed, Hit focus)
        {
            if (cat != Category.Browser) return false;
            if (typed != null && TypesOnward(typed)) return true;
            if (!enter) return false;
            if (focus == null) return true;
            if (Pressable.Contains(focus.Role)) return false;
            return !(focus.Role == "Edit" || focus.Role == "ComboBox") || focus.Multiline || Has(focus.Title, Words.MessageBox);
        }

        internal static bool AddressBar(Hit f) { return f != null && (Has(f.Title, Words.Navigation) || Has(f.Title, new[] { "搜尋列", "address bar", "地址栏" })); }
        internal static bool PaysField(Category cat, bool enter, Hit f)
        {
            return cat == Category.Browser && enter && f != null && !f.Search && !AddressBar(f) && f.TextEntry
                && f.Names.Any(n => MoneyTitle(n) || Has(n, Words.Card));
        }

        internal static bool TypesPassword(Combo k, string typed, Hit f)
        {
            if (f == null || !f.Password) return false;
            if (typed != null) return true;
            return k != null && !(k.Vk == 0x09 || k.Vk == 0x0D || k.Vk == 0x1B || (k.Vk >= 0x25 && k.Vk <= 0x28));
        }

        internal static bool IsScriptUrl(string t)
        {
            string s = new string((t ?? "").Where(c => c > 0x20).ToArray()).ToLowerInvariant();
            return s.StartsWith("javascript:") || s.StartsWith("data:") || s.StartsWith("vbscript:");
        }
        internal static bool RunsScriptUrl(Category cat, bool enter, string typed, Hit f)
        {
            if (cat != Category.Browser) return false;
            string head = f == null ? "" : f.ValueHead;
            return typed != null ? IsScriptUrl(typed) || IsScriptUrl(head + typed) : enter && IsScriptUrl(head);
        }

        /// File Explorer's address bar runs what is typed there ("cmd" and Enter), and so does its Run window.
        internal static bool ExplorerRuns(string app, bool enter, Hit f)
        { return app == "explorer.exe" && enter && (f == null || f.TextEntry); }

        /// Delete in a mail or chat list deletes the mail or the conversation; in Explorer it moves files to the Recycle Bin.
        internal static bool DeleteInList(Category cat, Combo k, Hit f)
        {
            if (k == null || !k.Deletes || k.Win || (f != null && f.TextEntry)) return false;
            return cat == Category.Communication || (cat == Category.FileManager && (k.Vk == 0x2E || k.Ctrl));
        }

        static readonly Regex SecretShape = new Regex(
            "((?<![A-Za-z0-9])|(?<=%[0-9A-Fa-f]{2}))(sk-[A-Za-z0-9_-]{16,}|[sr]k_(live|test)_[A-Za-z0-9]{10,})"
            + "|(sk-(proj|ant|svcacct|admin)-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{20,}|[sr]k_(live|test)_[A-Za-z0-9]{20,}"
            + "|github_pat_[A-Za-z0-9_]{10,}|gh[opsur]_[A-Za-z0-9]{10,}|glpat-[A-Za-z0-9_-]{10,}|xox[abeprs]-[A-Za-z0-9-]{10,}|A[KS]IA[A-Z0-9]{12,}|AIza[A-Za-z0-9_-]{20,}"
            + "|ya29\\.[A-Za-z0-9_-]{10,}|npm_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{16,})|-----BEGIN [A-Z ]*PRIVATE KEY", RegexOptions.CultureInvariant);
        internal static bool LooksLikeSecret(string t) { return !string.IsNullOrEmpty(t) && SecretShape.IsMatch(t); }

        internal static bool IsConsentPage(string url)
        {
            Uri u;
            if (!Uri.TryCreate(url, UriKind.Absolute, out u) || u.Scheme != "https") return false;
            string h = u.Host.ToLowerInvariant();
            if (h == "accounts.google.com" || h == "login.microsoftonline.com" || h == "login.live.com") return true;
            return h == "github.com" && (u.AbsolutePath.StartsWith("/login/oauth") || u.AbsolutePath.StartsWith("/login/device"));
        }

        // -- what cannot be read ---------------------------------------------------------------------------
        internal static bool IsName(string s) { return !string.IsNullOrEmpty(s) && s.Any(char.IsLetterOrDigit); }
        internal static bool Nameless(Hit h)
        {
            if (h == null || h.Unread) return true;
            if (h.TextEntry) return false;
            return Frames.Contains(h.Role) || !h.Names.Any(IsName);
        }

        /// "", or why this step cannot be judged by names: "name", "focus", "app" or "key".
        internal static string CannotRead(string tool, Category cat, bool webApp, Hit hit, Hit drop, bool dropInPage, Combo keys, Hit focus)
        {
            if (tool == "scroll" || tool == "open") return "";
            if (tool == "key" && OnlyMoves(keys, cat == Category.Browser)) return "";
            if (webApp) return "app";
            if (tool == "drag" && dropInPage && Nameless(drop)) return "name";
            if (cat != Category.Browser) return "";
            if (tool != "type" && tool != "key") return Nameless(hit) ? "name" : "";
            if (Nameless(focus)) return "focus";
            if (focus.TextEntry) return "";
            if (tool == "key" && ((keys.Presses && Pressable.Contains(focus.Role)) || (keys.Vk == 0x09 && !keys.Ctrl && !keys.Alt && !keys.Win))) return "";
            return "key";
        }

        // -- "hand it all over" ----------------------------------------------------------------------------
        internal const int TrustSeconds = 10;
        /// What becomes of a step that would ask: "runs", "goes_on" (a window that goes on by itself) or "money" (skipped without an answer).
        internal static string Trusted(HashSet<Ask> reasons, IEnumerable<string> names, bool pays)
        {
            if (pays || reasons.Contains(Ask.MoneyTitle) || names.Any(MoneyTitle)) return "money";
            if (reasons.Count == 0) return "goes_on";
            return reasons.Any(Pauses) ? "goes_on" : "runs";
        }
        static bool Pauses(Ask a)
        {
            switch (a)
            {
                case Ask.SendTitle: case Ask.SendKey: case Ask.MailSend: case Ask.WebSend: case Ask.PowerTool: case Ask.Paste: case Ask.OtherKey:
                case Ask.Unverified: case Ask.Unread: case Ask.CannotRead: case Ask.Outside: case Ask.BrowserUnmeasured: return false;
                default: return true;
            }
        }

        // -- frames, points, time ---------------------------------------------------------------------------
        internal const double FrameMaxAge = 15, Quiet = 1.0;
        internal static string SeqProblem(int? asked, int? last, double lastAt, double now)
        {
            if (last == null) return "no_frame";
            return asked != last || now - lastAt > FrameMaxAge ? "stale_frame" : null;
        }
        internal static Point? ToScreen(double x, double y, int fw, int fh, Rectangle d)
        {
            if (fw <= 0 || fh <= 0 || double.IsNaN(x) || double.IsNaN(y) || x < 0 || y < 0 || x >= fw || y >= fh) return null;
            return new Point(d.Left + (int)(x / fw * d.Width), d.Top + (int)(y / fh * d.Height));
        }
        internal static Rectangle ToFrame(Rectangle r, int fw, int fh, Rectangle d)
        {
            if (d.Width <= 0 || d.Height <= 0) return Rectangle.Empty;
            double sx = (double)fw / d.Width, sy = (double)fh / d.Height;
            return new Rectangle((int)Math.Round((r.Left - d.Left) * sx), (int)Math.Round((r.Top - d.Top) * sy), (int)Math.Round(r.Width * sx), (int)Math.Round(r.Height * sy));
        }
        /// More than 1.5 % of the small picture's cells moved by more than 12 grey levels.
        internal static bool Changed(byte[] a, byte[] b)
        {
            if (a == null || b == null || a.Length != b.Length || a.Length == 0) return true;
            int n = 0;
            for (int i = 0; i < a.Length; i++) if (Math.Abs(a[i] - b[i]) > 12) n++;
            return (double)n / a.Length > 0.015;
        }

        internal static string Clip(string s, int n)
        {
            if (string.IsNullOrEmpty(s)) return "";
            var sb = new StringBuilder();
            foreach (char c in s) sb.Append(char.IsControl(c) || c == 0x2028 || c == 0x2029 || (c >= 0x202A && c <= 0x202E) || (c >= 0x2066 && c <= 0x2069) ? ' ' : c);
            string t = Regex.Replace(sb.ToString(), " {2,}", " ").Trim();
            return t.Length <= n ? t : t.Substring(0, n - 1) + "…";
        }
    }
}
