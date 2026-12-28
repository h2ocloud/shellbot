// What the person reads. Two languages, chosen by Windows' display language.
using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;

namespace ShellBotComputer
{
    sealed class Line { internal string Text; internal bool Warn; internal Line(string t, bool w = false) { Text = t; Warn = w; } }

    sealed class Texts
    {
        internal string Title, Step, Handoff, AiSays, Program, Tab, AppsLabel, Whole, Missing, Unverified, Live, LiveNote, Free, FreeListed, FreeAll, Full, FullNote, Behind, BehindNote,
            Duration, Allow, AllowFree, AllowAsk, Deny, Done, HandoffNote, Covered, Minutes, Banner, BannerBackground, WaitingNote, Stop, StopKey, Action, On, Typed, For, Changed, StillAsks, GoesOn, MoneyWaits, WindowsNote;
        internal Dictionary<Ask, string> Why;
        internal Dictionary<string, string> Verb, Unread;

        static readonly Texts En = new Texts
        {
            Title = "An AI program asks to operate apps on this PC", Step = "An AI program asks to do this step", Handoff = "An AI program asks you to take over",
            AiSays = "AI says:", Program = "Program", Tab = "Tab command", AppsLabel = "Apps", Whole = "No app named: this is for the whole computer", Missing = "not found on this PC",
            Unverified = "unverified (any program could claim to be this)",
            Live = "Live (experimental): let it see the whole screen and use the mouse and keyboard",
            LiveNote = "Each time this AI looks during the session, a picture of the whole screen goes to it and its provider.",
            Free = "Don't ask each step for", FreeListed = "It still asks before steps that send, delete, pay, close, publish, grant access or type a password, in terminals and AI apps, and in every app not listed above.",
            FreeAll = "No app is named, so this covers the whole computer. It still asks before steps that send, delete, pay, close, publish, grant access or type a password, and in terminals and AI apps.",
            Full = "Hand it all over to the AI (experimental)", FullNote = "Nothing is asked step by step. Deleting, closing, publishing, granting access or a password shows a window that goes on by itself after 10 seconds. A payment waits 10 seconds and is skipped without an answer.",
            Behind = "Work in the background", BehindNote = "Only the apps above, by their buttons and fields: no pointer, no keys, no picture. It ends when you bring that app to the front.",
            Duration = "Without \"don't ask each step\" the session lasts 15 minutes.", Allow = "Allow", AllowFree = "Allow for {0} min, without asking each step", AllowAsk = "Allow for 15 min, asking at each step", Deny = "Deny",
            Done = "Done, hand it back to the AI", HandoffNote = "While this window is open the AI cannot read or act in this session. Click when you are done.",
            Covered = "Another window covers this one; move it away to continue", Minutes = "{0} min", Banner = "{0} is operating this PC · {1} min left", BannerBackground = "{0} is working in the background · {1} min left",
            WaitingNote = "The AI has stopped. Say the next thing · {0} min left", Stop = "Stop", StopKey = "Stop key: Ctrl+Alt+Esc",
            Action = "Step", On = "On", Typed = "Text it will type", For = "What for (AI says)", Changed = "The target changed app: the last step was in {0}, this one is in {1}",
            StillAsks = "Steps are not asked one by one now, but this one waits for you.", GoesOn = "Without an answer this step goes on by itself in {0} seconds. Deny to stop it.",
            MoneyWaits = "This step pays or moves money. Without an answer in {0} seconds it is skipped.",
            WindowsNote = "Windows does not stop other programs from using the mouse and keyboard, so this window governs only what an AI does through ShellBot.",
            Verb = new Dictionary<string, string> { { "click", "Clicking" }, { "drag", "Dragging" }, { "scroll", "Scrolling" }, { "type", "Typing" }, { "set_text", "Typing" }, { "key", "Pressing a key" }, { "press", "Pressing a button" }, { "open", "Opening an app" } },
            Unread = new Dictionary<string, string> { { "name", "The name of this button could not be read" }, { "focus", "It could not be read which field or button this goes to" }, { "app", "This app is a web page inside, so its buttons cannot be read reliably" }, { "key", "This key goes to something in a web page that is not a text field, where it can mean anything" } },
            Why = new Dictionary<Ask, string> {
                { Ask.PowerTool, "This app or field runs commands" }, { Ask.SendTitle, "This sends something" }, { Ask.SendKey, "This key sends something" }, { Ask.MailSend, "This key sends a mail" }, { Ask.WebSend, "Enter in a web page may send what was typed" },
                { Ask.DeleteTitle, "This deletes something" }, { Ask.DeleteKey, "This key deletes something" }, { Ask.BinDrop, "This drop puts things in the Recycle Bin" }, { Ask.Permanent, "This cannot be undone" },
                { Ask.CloseTitle, "This closes something" }, { Ask.CloseKey, "This key closes a tab or a window" }, { Ask.QuitKey, "This key quits a program" }, { Ask.CloseButton, "This closes a window (unsaved work may be lost)" }, { Ask.ClosingOther, "This closes, clears or resets something" },
                { Ask.MoneyTitle, "This may pay, order or move money" }, { Ask.PublishTitle, "This publishes something" }, { Ask.SharesTitle, "This shares or releases something" }, { Ask.GrantTitle, "This gives or takes away access" }, { Ask.MakesKey, "This makes a key or a token" },
                { Ask.DevTools, "This opens the browser's developer tools" }, { Ask.Paste, "This pastes the clipboard into a web page" }, { Ask.OtherKey, "This key goes to Windows itself or deletes for good" }, { Ask.AiMarked, "The AI marked this step as important" },
                { Ask.Unread, "What is under the pointer could not be read" }, { Ask.Password, "This types a password" }, { Ask.ScriptUrl, "This address runs code" }, { Ask.Secret, "The text looks like a key or a token" }, { Ask.Consent, "This gives another service access to your account" },
                { Ask.Outside, "This app is not one you allowed at the start" }, { Ask.BrowserUnmeasured, "Reading this browser's page buttons has not been checked (only Chrome's has)" } }
        };

        static readonly Texts Zh = new Texts
        {
            Title = "有 AI 程式要求操作這台電腦上的 App", Step = "有 AI 程式要做這一步", Handoff = "有 AI 程式請你接手",
            AiSays = "AI 自述：", Program = "程式", Tab = "分頁指令", AppsLabel = "App", Whole = "沒有指定 App：範圍是整台電腦", Missing = "這台電腦上找不到",
            Unverified = "未驗證（任何程式都可以冒充）",
            Live = "即時模式（實驗）：讓它看整個螢幕，並使用滑鼠和鍵盤",
            LiveNote = "session 期間，這個 AI 每看一次畫面，整個螢幕的畫面就會送給它和它的供應商。",
            Free = "這段時間不逐步問：", FreeListed = "送出、刪除、付款、關閉、發布、授權、輸入密碼，還有終端機、AI 類 App 和上面沒列出的 App，仍然會先問你。",
            FreeAll = "它沒有指定 App，所以範圍是整台電腦。送出、刪除、付款、關閉、發布、授權、輸入密碼，還有終端機和 AI 類 App，仍然會先問你。",
            Full = "全部交給 AI（實驗）", FullNote = "不再逐步問。刪除、關閉、發布、授權、輸入密碼會跳視窗，10 秒沒回應就繼續；付款會等你 10 秒，沒回應就跳過不做。",
            Behind = "在背景做", BehindNote = "只碰上面列出的 App，用它的按鈕和欄位：不動滑鼠、不按鍵、不截圖。你把那個 App 切到前面就會結束。",
            Duration = "沒勾「不逐步問」時，這次 session 是 15 分鐘。", Allow = "允許", AllowFree = "允許 {0} 分鐘，不逐步問", AllowAsk = "允許 15 分鐘，逐步問", Deny = "拒絕",
            Done = "我做完了，交還給 AI", HandoffNote = "這個視窗開著的時候，AI 在這個 session 裡不能讀也不能動。做完再按。",
            Covered = "有其他視窗蓋住這個視窗，移開後才能按", Minutes = "{0} 分鐘", Banner = "{0} 正在操作這台電腦 · 剩 {1} 分鐘", BannerBackground = "{0} 正在背景工作 · 剩 {1} 分鐘",
            WaitingNote = "AI 停下來了，請說下一句 · 剩 {0} 分鐘", Stop = "停止", StopKey = "停止鍵：Ctrl+Alt+Esc",
            Action = "動作", On = "對象", Typed = "要打的字", For = "目的（AI 說的）", Changed = "對象換了 App：上一步在 {0}，這一步在 {1}",
            StillAsks = "現在不逐步問，但這一步要等你決定。", GoesOn = "{0} 秒內沒回應，這一步會自己繼續。不要做就按拒絕。",
            MoneyWaits = "這一步會付款或轉帳。{0} 秒內沒回應就跳過不做。",
            WindowsNote = "Windows 不會擋其他程式使用滑鼠和鍵盤，所以這個視窗只管得到 AI 透過 ShellBot 做的動作。",
            Verb = new Dictionary<string, string> { { "click", "正在點擊" }, { "drag", "正在拖曳" }, { "scroll", "正在捲動" }, { "type", "正在打字" }, { "set_text", "正在打字" }, { "key", "正在按鍵" }, { "press", "正在按按鈕" }, { "open", "正在開啟 App" } },
            Unread = new Dictionary<string, string> { { "name", "讀不到這個按鈕的名稱" }, { "focus", "讀不到這會送到哪個欄位或按鈕" }, { "app", "這個 App 裡面是網頁，按鈕讀不可靠" }, { "key", "這個按鍵會送到網頁裡不是文字欄的地方，網頁可以給它任何意思" } },
            Why = new Dictionary<Ask, string> {
                { Ask.PowerTool, "這個 App 或欄位會執行指令" }, { Ask.SendTitle, "這會送出東西" }, { Ask.SendKey, "這個按鍵會送出東西" }, { Ask.MailSend, "這個按鍵會寄出郵件" }, { Ask.WebSend, "在網頁裡按 Enter 可能會把打的字送出去" },
                { Ask.DeleteTitle, "這會刪除東西" }, { Ask.DeleteKey, "這個按鍵會刪除東西" }, { Ask.BinDrop, "這會把東西丟進資源回收筒" }, { Ask.Permanent, "這沒辦法復原" },
                { Ask.CloseTitle, "這會關閉東西" }, { Ask.CloseKey, "這個按鍵會關閉分頁或視窗" }, { Ask.QuitKey, "這個按鍵會結束程式" }, { Ask.CloseButton, "這會關閉視窗（沒存檔的內容可能會不見）" }, { Ask.ClosingOther, "這會關閉、清除或重設東西" },
                { Ask.MoneyTitle, "這可能會付款、下單或轉帳" }, { Ask.PublishTitle, "這會發布東西" }, { Ask.SharesTitle, "這會分享或發行東西" }, { Ask.GrantTitle, "這會給出或收回權限" }, { Ask.MakesKey, "這會產生金鑰或權杖" },
                { Ask.DevTools, "這會打開瀏覽器的開發人員工具" }, { Ask.Paste, "這會把剪貼簿貼進網頁" }, { Ask.OtherKey, "這個按鍵是給 Windows 本身的，或會永久刪除" }, { Ask.AiMarked, "AI 把這一步標成重要" },
                { Ask.Unread, "讀不到指標底下是什麼" }, { Ask.Password, "這會輸入密碼" }, { Ask.ScriptUrl, "這個網址會執行程式碼" }, { Ask.Secret, "這段字看起來像金鑰或權杖" }, { Ask.Consent, "這會讓別的服務存取你的帳號" },
                { Ask.Outside, "這個 App 不在你一開始允許的清單裡" }, { Ask.BrowserUnmeasured, "這個瀏覽器的網頁按鈕還沒驗證過讀得準不準（只有 Chrome 驗過）" } }
        };

        internal static readonly bool Chinese = CultureInfo.InstalledUICulture.Name.StartsWith("zh") || CultureInfo.CurrentUICulture.Name.StartsWith("zh");
        internal static Texts Get { get { return Chinese ? Zh : En; } }

        internal static string AiName(string ai)
        {
            switch (ai) { case "claude": return "Claude Code"; case "codex": return "Codex"; case "grok": return "Grok"; case "agy": return "Antigravity"; default: return ai; }
        }

        internal static List<Line> StepLines(string desc, string app, string drop, string typed, string intent, HashSet<Ask> why, string unread, bool free, string trust, string before)
        {
            var t = Get;
            string name = Apps.NameOf(app) ?? app;
            bool elsewhere = drop != null && drop != app;
            var l = new List<Line> { new Line(t.Action + ": " + Rules.Clip(desc, 200)), new Line(t.On + ": " + Rules.Clip(name, 60) + " (" + app + ")" + (elsewhere ? " → " + Rules.Clip(Apps.NameOf(drop) ?? drop, 60) : ""), elsewhere) };
            if (!string.IsNullOrEmpty(intent)) l.Add(new Line(t.For + ": " + intent));
            if (typed != null) l.Add(new Line(t.Typed + ": " + Rules.Clip(typed, 2000), true));
            if (unread.Length > 0) l.Add(new Line(t.Unread[unread], true));
            foreach (var w in why.OrderBy(x => x)) { string s; if (t.Why.TryGetValue(w, out s)) l.Add(new Line(s, true)); }
            if (before != null && before != app) l.Add(new Line(string.Format(t.Changed, Apps.NameOf(before) ?? before, name), true));
            if (trust != null) l.Add(new Line(string.Format(trust == "money" ? t.MoneyWaits : t.GoesOn, Rules.TrustSeconds), true));
            else if (free) l.Add(new Line(t.StillAsks));
            return l;
        }
    }
}
