import AppKit
import Foundation

// The approval panel. The content is a pure model (PanelModel) built only from facts the helper
// found itself; the caller's own words go in one separate, truncated, plain-text field.

struct PanelStrings: Equatable {
    let title: String
    let aiLabel: String
    let programLabel: String
    let teamLabel: String
    let unsigned: String
    let commandLabel: String
    let folderLabel: String
    let appsLabel: String
    let notInstalled: String
    let aiSaysLabel: String
    let foregroundBox: String
    let selectAll: String
    let allow: String
    let deny: String
    let durationNote: String
    let durationFreeNote: String
    let unverified: String
    let sessionLabel: String
    let unusual: String
    let covered: String
    let tmuxFirst: String      // %@ = first 12 characters of the cdhash
    let tmuxChanged: String    // first %@ = last seen, second %@ = now
    let handoffTitle: String
    let handBack: String
    let handoffNote: String
    let liveBox: String
    let liveNote: String
    /// Under the live box when there is no "don't ask each step" box (an unverified AI).
    let everyStepNote: String
    /// Which apps "don't ask each step" covers: the listed ones, or (none listed) the whole computer.
    let freeForListed: String
    let freeForAll: String
    let wholeComputer: String
    let outsideApps: String
    /// What Allow gives, on the button itself; %d = minutes.
    let allowFree: String
    let allowFreeAll: String    // the same when no app was named
    let allowAsking: String
    let allowPlain: String
    let actionTitle: String
    let actionLabel: String
    let typedLabel: String
    let targetLabel: String
    let closeKeyWarn: String
    let closeMenuWarn: String
    let appChangedWarn: String  // first %@ = the app of the last step, second %@ = this step's app
    let freeBox: String
    let freeNote: String
    let minutes: String         // %d = minutes
    let freeStillAsks: String
    /// On a step panel in "don't ask each step": a browser other than the one measured, so every step in it asks.
    let browserEveryStep: String
    let closeButtonWarn: String
    let trashDropWarn: String
    let unreadWarn: String
    /// LiveRules.cannotRead: no name, no known focus, an app that is a web page inside.
    let noNameWarn: String
    let noFocusWarn: String
    let pageKeyWarn: String
    let webAppWarn: String
    /// A plain hint on a step panel (never a warning); %@ = the free-run checkbox's label as the session request panel shows it.
    let freeHint: String
    /// "Hand it all over": its box and note on the session request panel; on a step's panel, what happens without an answer
    /// (%d = FullTrust.seconds).
    var fullBox = ""
    var fullNote = ""
    var fullGoesOn = ""
    var fullMoneyWaits = ""

    static let en = PanelStrings(
        title: "An AI program asks to operate apps on this Mac",
        aiLabel: "AI", programLabel: "Program", teamLabel: "Signed by team",
        unsigned: "(not signed by a team)", commandLabel: "Tab command", folderLabel: "Tab folder",
        appsLabel: "Apps", notInstalled: "not found on this Mac", aiSaysLabel: "AI says:",
        foregroundBox: "Allow foreground mode (moves the pointer)", selectAll: "Select all", allow: "Allow", deny: "Deny",
        durationNote: "If you allow it, this lasts 15 minutes.",
        durationFreeNote: "If you allow it, this lasts 15 minutes, or the time chosen above when that box is ticked.",
        unverified: "unverified (any program could claim to be this)",
        sessionLabel: "Tab session", unusual: "unusual",
        covered: "Another window is covering this panel; move it away to continue",
        tmuxFirst: "First use of this tmux (cdhash starts %@)",
        tmuxChanged: "tmux was replaced: last time %@..., now %@...",
        handoffTitle: "An AI program asks you to take over",
        handBack: "Done, hand it back to the AI",
        handoffNote: "While this window is open the AI cannot read or act in this session. Click when you are done.",
        liveBox: "Live (experimental): let it see the whole screen and use the mouse and keyboard",
        liveNote: "Live: each time this AI looks during the session (it may look again and again), a picture of the whole screen "
            + "goes to it and its provider.",
        everyStepNote: "Browsers, mail and chat, money and file apps, terminals and other AI apps still ask you before every step.",
        freeForListed: " This covers only the apps listed above; in any other app every step asks you.",
        freeForAll: " No app is named, so this covers the whole computer.",
        wholeComputer: "No app named: this is for the whole computer",
        outsideApps: "This app is not one you allowed at the start, so every step in it waits for you",
        allowFree: "Allow for %d min, without asking each step", allowFreeAll: "Allow the whole computer for %d min, without asking each step",
        allowAsking: "Allow for %d min, asking at each step", allowPlain: "Allow for %d min",
        actionTitle: "An AI program asks to do this step",
        actionLabel: "Step", typedLabel: "Text it will type", targetLabel: "On",
        closeKeyWarn: "This key closes or deletes something in that app",
        closeMenuWarn: "This menu item closes, quits, deletes or empties something in that app",
        appChangedWarn: "The target changed app: the last step was in %@, this one is in %@",
        freeBox: "Don't ask each step for (experimental):",
        freeNote: "While this is ticked it finishes the job without asking you at each step; clear it to be asked every time. "
            + "It still asks before steps it can tell will send, delete, pay, close, publish, share, grant access, make a key, fill in a password or paste in a browser, "
            + "and before every step in terminals and AI apps. In Chrome it reads the page's buttons during the session and asks when a button's name cannot be read; "
            + "a key pressed on a page where no text field has the focus asks too. In other browsers, and in Electron-type apps (a web page inside), every step asks. "
            + "Elsewhere, including apps that show their pages with the system's web view, a button with no readable label is not recognised and is not asked. "
            + "A drag is judged where it starts and where it lands. Finance apps, remote desktop, VPN, passwords and System Settings stay off limits. The stop key ends it at any time; locking the screen ends it. Every step is logged (app and button, not what is typed).",
        minutes: "%d min",
        freeStillAsks: "Steps are not asked one by one now, but this one could send, delete, pay, close, publish, share, grant something, make a key, type a password, paste or run code, so it waits for you",
        browserEveryStep: "Steps are not asked one by one now, but reading this browser's page buttons has not been checked (only Chrome's has), so every step in it waits for you",
        closeButtonWarn: "This click closes a window (unsaved work may be lost)",
        trashDropWarn: "This drop puts things in the Trash",
        unreadWarn: "What is under the pointer could not be read (screen edge), so this step waits for you",
        noNameWarn: "The name of this button could not be read, so this step waits for you",
        noFocusWarn: "It could not be read which field or button this goes to, so this step waits for you",
        pageKeyWarn: "This key goes to something in a web page that is not a text field, where a page can give a key any meaning, so this step waits for you",
        webAppWarn: "This app does not let ShellBot read its buttons reliably, so its steps wait for you",
        freeHint: "Asked at every step? Next time you allow, leave \u{201C}%@\u{201D} ticked (sending, deleting, paying and terminals still ask)",
        fullBox: "Hand it all over to the AI (experimental)",
        fullNote: "Nothing is asked step by step. Only deleting, closing, publishing, granting access, making a key or typing a password shows a window: if you do not answer in 10 seconds, it goes on. A step that can be seen to pay or move money waits for you: without an answer in 10 seconds it is skipped and sent to your phone. A button whose name cannot be read or does not show it pays (a plain “Confirm”) may run. With this box the apps listed above are no longer a limit: other apps are not asked either, and commands in a terminal run, deletes included. Sending is not asked: an AI misled by text in a page or a message can send without asking you.",
        fullGoesOn: "Hand it all over: without an answer this step goes on by itself in %d seconds. Deny to stop it.",
        fullMoneyWaits: "Hand it all over: this step pays or moves money. Without an answer in %d seconds it is skipped (not done) and sent to your phone.")

    static let zhHant = PanelStrings(
        title: "有 AI 程式要求操作這台 Mac 上的 App",
        aiLabel: "AI", programLabel: "程式", teamLabel: "簽章團隊",
        unsigned: "（沒有團隊簽章）", commandLabel: "分頁指令", folderLabel: "分頁資料夾",
        appsLabel: "App", notInstalled: "這台 Mac 上找不到", aiSaysLabel: "AI 自述：",
        foregroundBox: "允許前景模式（會移動滑鼠指標）", selectAll: "全選", allow: "允許", deny: "拒絕",
        durationNote: "允許後有效 15 分鐘。",
        durationFreeNote: "允許後有效 15 分鐘；勾了上面的「不逐步問」就是選的時間。",
        unverified: "未驗證（任何程式都可以冒充）",
        sessionLabel: "分頁 session", unusual: "不尋常",
        covered: "有其他視窗蓋住這個面板，移開後才能按",
        tmuxFirst: "第一次使用這個 tmux（cdhash 前 12 碼 %@）",
        tmuxChanged: "tmux 換過了：上次 %@…，現在 %@…",
        handoffTitle: "有 AI 程式請你接手",
        handBack: "我做完了，交還給 AI",
        handoffNote: "這個視窗開著的時候，AI 在這個 session 裡不能讀也不能動。做完再按。",
        liveBox: "即時模式（實驗）：讓它看整個螢幕，並使用滑鼠和鍵盤",
        liveNote: "即時模式：session 期間，這個 AI 每看一次畫面（它可以一直看），整個螢幕的畫面就會送給它和它的供應商。",
        everyStepNote: "瀏覽器、郵件和聊天、金錢、檔案、終端機和其他 AI 類 App 每一步仍會先問你。",
        freeForListed: "只限上面列出的 App；其他 App 每一步都會先問你。",
        freeForAll: "它沒有指定 App，所以範圍是整台電腦。",
        wholeComputer: "沒有指定 App：範圍是整台電腦",
        outsideApps: "這個 App 不在你一開始允許的清單裡，所以每一步都等你決定",
        allowFree: "允許 %d 分鐘，不逐步問", allowFreeAll: "允許整台電腦 %d 分鐘，不逐步問",
        allowAsking: "允許 %d 分鐘，逐步問", allowPlain: "允許 %d 分鐘",
        actionTitle: "有 AI 程式要做這一步",
        actionLabel: "動作", typedLabel: "要打的字", targetLabel: "對象",
        closeKeyWarn: "這個按鍵會關掉或刪掉那個 App 裡的東西",
        closeMenuWarn: "這個選單項會關掉、結束、刪除或清空那個 App 裡的東西",
        appChangedWarn: "目標換了 App：上一步在 %@，這一步在 %@",
        freeBox: "這段時間不逐步問（實驗）：",
        freeNote: "勾著的時候它會自己做完，不會每一步都問你；想每一步都確認就取消勾選。"
            + "看得出會送出、刪除、付款、關閉、發布、分享、授權、產生金鑰、打密碼或在瀏覽器貼上的步驟，以及終端機和 AI 類 App 裡的每一步，仍會先問你。在 Chrome 裡，操作期間讀得到網頁按鈕，讀不到名稱的就問；"
            + "網頁上焦點不在輸入欄時按鍵也會問。其他瀏覽器和 Electron 類 App（裡面是網頁）每一步都問。"
            + "其他 App（包括用系統網頁元件顯示頁面的 App）裡讀不到文字的按鈕認不出來，不會問。拖曳的起點和放下的地方都會檢查。"
            + "金融 App、遠端桌面、VPN、密碼和系統設定一律不碰。停止鍵隨時有效，鎖定螢幕就結束。每一步都記在稽核紀錄（App 和按鈕，不記打的字）。",
        minutes: "%d 分鐘",
        freeStillAsks: "現在不逐步問，但這一步可能會送出、刪除、付款、關閉、發布、分享、授權、產生金鑰、打密碼、貼上或執行程式碼，所以等你決定",
        browserEveryStep: "現在不逐步問，但這個瀏覽器的網頁按鈕還沒驗證過讀不讀得到（目前只有 Chrome 驗證過），所以在裡面每一步都等你決定",
        closeButtonWarn: "這一下會關掉視窗（沒存的內容可能會不見）",
        trashDropWarn: "這樣放下會把東西丟到垃圾桶",
        unreadWarn: "讀不到指標下面是什麼（螢幕邊緣），所以這一步等你決定",
        noNameWarn: "讀不到這個按鈕的名稱，所以這一步等你決定",
        noFocusWarn: "讀不到這會送到哪個欄位或按鈕，所以這一步等你決定",
        pageKeyWarn: "這個按鍵會送到網頁裡不是輸入欄的地方，網頁可以讓按鍵做任何事，所以這一步等你決定",
        webAppWarn: "這個 App 的按鈕名稱讀不準，所以每一步都等你決定",
        freeHint: "每一步都要問？下次允許時讓「%@」保持勾選（傳送、刪除、付款、終端機仍會問）",
        fullBox: "全權交給 AI（實驗）",
        fullNote: "不會一步一步問。只有刪除、關閉、發布、開權限、產生金鑰、打密碼會跳出視窗，10 秒內你沒回應就照做。看得出是付款或轉帳的步驟會等你：10 秒內沒回應就跳過不做，並通知你的手機；按鈕讀不到名稱、或名稱看不出是付款（例如只寫「確認」）時，可能直接做。勾了這格，上面「只限列出的 App」就不再適用：清單外的 App 也不再問，終端機裡的指令直接執行，包括刪除。送出不會再問：AI 若被網頁或訊息裡的文字誤導，會直接送出。",
        fullGoesOn: "全權交給 AI：你沒回應的話，這一步 %d 秒後自己繼續。要擋就按拒絕。",
        fullMoneyWaits: "全權交給 AI：這一步會付款或轉帳。%d 秒內沒回應就跳過不做，並通知你的手機。")

    /// The free-run checkbox's label as the panel shows it, without the colon that leads into the lengths beside it.
    var freeBoxName: String {
        freeBox.trimmingCharacters(in: CharacterSet(charactersIn: ":：").union(.whitespaces))
    }

    /// The label of Allow for what is ticked right now.
    func allowTitle(live: Bool, free: Bool, minutes: Int, namedApps: Bool = true) -> String {
        live && free ? String(format: namedApps ? allowFree : allowFreeAll, minutes) : String(format: live ? allowAsking : allowPlain, PanelStrings.plainMinutes)
    }
    static let plainMinutes = 15        // Limits.sessionTTL

    /// The hint line for a step panel, with the checkbox's real label in it.
    var freeHintText: String { freeHint.replacingOccurrences(of: "%@", with: freeBoxName) }

    /// Chosen by the macOS preferred languages. Traditional Chinese or English; Japanese can come later.
    static func choose(languages: [String]) -> PanelStrings {
        for lang in languages {
            let l = lang.lowercased()
            if l.hasPrefix("zh") { return .zhHant }
            if l.hasPrefix("en") { return .en }
        }
        return .en
    }
}

/// What the helper found out about one app. The name comes from the helper's own lookup of the bundle id.
struct AppFact: Equatable {
    let bundleID: String
    let name: String?
}

struct PanelLine: Equatable {
    let text: String
    /// Shown in red: something the person should look at twice. A warning, not a refusal.
    let warn: Bool
    /// A quiet, plain hint (grey, regular weight): neither a fact nor a warning.
    var hint: Bool = false
}

/// How the tmux the helper just checked compares with the one the person approved last time (12 hex characters each).
enum TmuxFact: Equatable {
    case same
    case first(now: String)
    case changed(last: String, now: String)

    /// `last` is what the store holds, `now` the checked cdhash.
    static func compare(last: String?, now: String) -> TmuxFact {
        let n = String(now.prefix(12))
        guard let l = last, !l.isEmpty else { return .first(now: n) }
        return l == now ? .same : .changed(last: String(l.prefix(12)), now: n)
    }
}

/// The two things the panel is used for. Same window, same facts, same click gates.
enum PanelKind: Equatable {
    case approval
    /// "Please take over": one button that hands the session back to the AI.
    case handoff
    /// One live step the helper rated L3: the step, the text it types and the helper's own picture of the target.
    case action
}

struct PanelModel: Equatable {
    static let aiSaysLimit = 300
    static let shells: Set<String> = ["zsh", "bash", "sh", "fish"]

    let kind: PanelKind
    let aiKind: String
    let aiPath: String
    let aiTeamID: String?
    let verified: Bool
    let sessionName: String
    let paneCommand: String
    let paneCwd: String
    let sessionNameUnusual: Bool
    let commandUnusual: Bool
    let apps: [AppFact]
    /// The only field that holds something the caller wrote.
    let aiSays: String
    let strings: PanelStrings
    /// Set when the tmux the helper checked is not the one the person last approved.
    let tmuxFact: TmuxFact
    /// The AI asked for live mode: the approval panel shows the live box (PanelDefaults says whether it starts ticked).
    var liveAsked: Bool = false
    /// An action panel: what the step is, each line from the helper's own facts, and its own picture of the target.
    var actionLines: [PanelLine] = []
    var actionImage: Data? = nil
    /// The window offers "hand it over" (GrantRules.offered), with the internal sites it lists (kept if Allow is clicked).
    var grantOffered: Bool = false
    var grantSites: [SiteRule] = []
    var grantSitesIgnored: Int = 0
    /// The AI asked for background mode: the window shows that box, ticked.
    var backgroundAsked: Bool = false

    static func make(caller: CallerInfo, paneFacts: PaneFacts, sessionName: String, apps: [AppFact], reason: String,
                     languages: [String], tmuxFact: TmuxFact = .same, kind: PanelKind = .approval) -> PanelModel {
        PanelModel(kind: kind, aiKind: caller.ai.rawValue, aiPath: caller.aiPath ?? "?", aiTeamID: caller.aiTeamID,
                   verified: caller.verified, sessionName: sanitize(sessionName, limit: 80),
                   paneCommand: sanitize(paneFacts.command, limit: 400), paneCwd: sanitize(paneFacts.cwd, limit: 400),
                   sessionNameUnusual: !sessionNameIsUsual(sessionName),
                   commandUnusual: !commandIsUsual(rootPath: paneFacts.rootPath, rootArgs: paneFacts.rootArgs),
                   apps: apps, aiSays: sanitize(reason), strings: PanelStrings.choose(languages: languages),
                   tmuxFact: tmuxFact)
    }

    /// ShellBot names its tabs' tmux sessions sf_s<number>.
    static func sessionNameIsUsual(_ name: String) -> Bool {
        name.range(of: "^sf_s[0-9]+$", options: .regularExpression) != nil
    }

    /// A tab normally runs a known AI program or a login shell.
    static func commandIsUsual(rootPath: String, rootArgs: [String]) -> Bool {
        if AITable.match(path: rootPath, args: { rootArgs }) != nil { return true }
        return shells.contains((rootPath as NSString).lastPathComponent)
    }

    /// Plain text only: control characters become spaces, and at most `limit` characters are kept.
    static func sanitize(_ text: String, limit: Int = aiSaysLimit) -> String {
        let cleaned = String(text.unicodeScalars.map { s -> Character in
            (s.value < 0x20 || s.value == 0x7F || (0x80...0x9F).contains(s.value) || s.value == 0x2028 || s.value == 0x2029)
                ? " " : Character(s)
        })
        return String(cleaned.prefix(limit))
    }

    /// Every line the panel shows apart from the "AI says" box.
    var factEntries: [PanelLine] {
        var lines = [
            PanelLine(text: "\(strings.aiLabel): \(aiKind)", warn: false),
            PanelLine(text: "\(strings.programLabel): \(aiPath)", warn: false),
            PanelLine(text: "\(strings.teamLabel): \(aiTeamID ?? strings.unsigned)", warn: false),
        ]
        if !verified { lines.append(PanelLine(text: "\(strings.aiLabel): \(strings.unverified)", warn: true)) }
        lines.append(PanelLine(text: "\(strings.sessionLabel): \(sessionName)" + (sessionNameUnusual ? " (\(strings.unusual))" : ""),
                               warn: sessionNameUnusual))
        lines.append(PanelLine(text: "\(strings.commandLabel): \(paneCommand)" + (commandUnusual ? " (\(strings.unusual))" : ""),
                               warn: commandUnusual))
        lines.append(PanelLine(text: "\(strings.folderLabel): \(paneCwd)", warn: false))
        switch tmuxFact {
        case .same: break
        case .first(let now):
            lines.append(PanelLine(text: strings.tmuxFirst.replacingOccurrences(of: "%@", with: now), warn: true))
        case .changed(let last, let now):
            var text = strings.tmuxChanged
            text = text.replacingOccurrences(of: "%@", with: last, options: [], range: text.range(of: "%@"))
            text = text.replacingOccurrences(of: "%@", with: now)
            lines.append(PanelLine(text: text, warn: true))
        }
        if apps.isEmpty && liveAsked && kind == .approval {
            lines.append(PanelLine(text: strings.wholeComputer, warn: true))
        }
        for app in apps {
            lines.append(PanelLine(text: "\(strings.appsLabel): \(app.name ?? strings.notInstalled) (\(app.bundleID))", warn: false))
        }
        return lines
    }

    var factLines: [String] { factEntries.map { $0.text } }
}

enum PanelResult: Equatable {
    case allow(foreground: Bool, live: Bool = false, freeMinutes: Int = 0, grant: GrantChoice? = nil, background: Bool = false,
               fullTrust: Bool = false)
    case deny
    /// A hand-over panel: the person clicked the button, or closed the window.
    case handBack
    /// A step's panel under "hand it all over": nobody answered within FullTrust.seconds (only the helper's timer closes it so).
    case unanswered

    /// The countdown ran out. A Deny the click gate ignored (not a real click, or the window was covered as it was pressed) still
    /// counts: the person tried to stop it, so it must not go on. Without one it is unanswered.
    static func whenUnanswered(denyTried: Bool) -> PanelResult { denyTried ? .deny : .unanswered }
}

/// How the window for a live request opens. For a verified AI that named its apps both boxes, "Live" and "don't ask each
/// step", start ticked: one Allow lets it finish the job, and the person clears a box to be asked at each step or to keep it
/// in the background. Named no app: only Live is ticked, for the whole computer is the person's to give. An unverified AI is
/// asked at every step anyway, so nothing is ticked for it. Allow itself still needs a hardware click.
enum PanelDefaults {
    static let minutes = 30

    static func ticked(liveAsked: Bool, verified: Bool) -> Bool { liveAsked && verified }
    static func freeTicked(liveAsked: Bool, verified: Bool, namedApps: Bool) -> Bool {
        ticked(liveAsked: liveAsked, verified: verified) && namedApps
    }
    /// An unverified AI gets no "Select all": one click would show it the whole screen, a box it opens without on purpose.
    static func offersSelectAll(liveAsked: Bool, verified: Bool) -> Bool { liveAsked && verified }
}

/// The boxes of the session request panel as one value (nil: this panel has no such box). Pure, for the tests.
/// Live includes the foreground mode (Policy.settle), so while it is ticked the foreground box shows as ticked and
/// is not a choice of its own; unticking Live gives the box back as the person left it.
struct PanelBoxes: Equatable {
    var foreground: Bool
    var live: Bool?
    var free: Bool?
    /// "Hand it over" and its kinds (nil: not offered). The internal sites box is not part of "Select all".
    var grant: Bool? = nil
    var kinds: Set<GrantKind> = []
    /// "Hand it all over" (nil: not offered). "Select all" leaves it as it is: it is ticked only on its own.
    var full: Bool? = nil

    var foregroundShown: Bool { foreground || live == true }
    var foregroundIsChoice: Bool { live != true }
    /// Every box this panel has, ticked: the hand-over and its three kinds too. It adds no box.
    var selectingAll: PanelBoxes {
        PanelBoxes(foreground: true, live: live.map { _ in true }, free: free.map { _ in true }, grant: grant.map { _ in true },
                   kinds: grant == nil ? kinds : Set(GrantKind.allCases), full: full)
    }
    var allShown: Bool { foregroundShown && live != false && free != false && grant != false && (grant == nil || kinds.count == GrantKind.allCases.count) }
    /// The hand-over counts only with Live and "don't ask each step" ticked.
    var grantAvailable: Bool { live == true && free == true }
    /// "Hand it all over" counts only with Live and "don't ask each step" ticked.
    var fullAvailable: Bool { live == true && free == true }
}

/// Does a click land inside a control? Both arguments are in window coordinates.
enum PanelHit {
    static func contains(locationInWindow: CGPoint, controlFrameInWindow: CGRect) -> Bool {
        controlFrameInWindow.contains(locationInWindow)
    }
}

/// Is this event a real click of the person on this control? Pure, so the unit tests can feed it every
/// shape of synthetic click. A click that an app posted (CGEventPost, accessibility, AppleScript) carries
/// the sender's pid in the event; a real one carries 0. The event must also be a fresh left-mouse-up in
/// this panel and inside the bounds of the control, so a real click somewhere else in the panel cannot
/// vouch for an accessibility press of a button. Allow, Deny, the foreground box and the hand-back
/// button all go through here.
enum HardwareClick {
    static let maxAge: TimeInterval = 2

    static func isGenuine(isLeftMouseUp: Bool, inThisPanel: Bool, age: TimeInterval, locationInWindow: CGPoint,
                          controlFrameInWindow: CGRect, sourcePid: Int64) -> Bool {
        guard isLeftMouseUp, inThisPanel else { return false }
        guard age < maxAge else { return false }
        guard PanelHit.contains(locationInWindow: locationInWindow, controlFrameInWindow: controlFrameInWindow) else { return false }
        return sourcePid == 0
    }
}

/// One entry of the on-screen window list, in Core Graphics coordinates (origin at the top left of the primary display).
struct WindowInfo: Equatable {
    let ownerPid: Int32
    let alpha: Double
    let bounds: CGRect
    /// macOS's own see-through layer over a whole screen (PanelOcclusion.isSystemScreenLayer): not a cover.
    var systemScreenLayer: Bool = false
}

/// Is a control covered by another program's window? The list holds the windows above the panel.
enum PanelOcclusion {
    /// Programs whose window over a whole screen is macOS's own see-through layer, not something drawn over
    /// the panel: Notification Center keeps one over the main screen, the Dock one over its screen (seen on
    /// macOS 26 and later, where they made every click on the panel count as covered). Both live under
    /// /System, which nothing else can write to. Window Server and loginwindow are not here: their windows
    /// over a whole screen are the locked screen, and must keep blocking.
    static let systemScreenLayerOwners: Set<String> = [
        "/System/Library/CoreServices/NotificationCenter.app/Contents/MacOS/NotificationCenter",
        "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock",
    ]

    /// Such a layer: owned by one of those programs and exactly one whole screen (to a point), so a
    /// notification banner or any smaller window of theirs still counts as a cover.
    static func isSystemScreenLayer(ownerPath: String, bounds: CGRect, screens: [CGRect]) -> Bool {
        guard systemScreenLayerOwners.contains(ownerPath) else { return false }
        return screens.contains { s in
            abs(s.minX - bounds.minX) <= 1 && abs(s.minY - bounds.minY) <= 1
                && abs(s.width - bounds.width) <= 1 && abs(s.height - bounds.height) <= 1
        }
    }

    /// A window above the panel blocks the control when another program owns it, it is not fully
    /// transparent, it is not macOS's own layer over a whole screen, and it overlaps the control.
    /// `control` is in the same (Core Graphics) coordinates.
    static func blocked(windows: [WindowInfo], control: CGRect, ownPid: Int32) -> Bool {
        windows.contains { w in
            guard w.ownerPid != ownPid, w.alpha > 0, !w.systemScreenLayer else { return false }
            let overlap = w.bounds.intersection(control)
            return !overlap.isNull && overlap.width > 0 && overlap.height > 0
        }
    }

    /// AppKit screen coordinates have their origin at the bottom left of the primary display; Core
    /// Graphics window bounds have it at the top left. `primaryHeight` is the primary display's height.
    static func toCoreGraphics(appKitRect r: CGRect, primaryHeight: CGFloat) -> CGRect {
        CGRect(x: r.origin.x, y: primaryHeight - (r.origin.y + r.size.height), width: r.size.width, height: r.size.height)
    }
}

/// Decides whether a press on the panel counts, from what was seen over time. Pure: the panel feeds
/// it samples (25 per second) and the press events; it never looks at a window itself.
///
/// A press is accepted only if all three hold:
///   1. nothing covered the panel for `cleanFor` seconds before the mouse went down (the clean time
///      starts at the later of the moment the panel was shown and the last covered sample);
///   2. no sample between the down and the up was covered;
///   3. a fresh check at the up is clean.
struct CoverGate {
    static let cleanSeconds: TimeInterval = 1.0

    enum Decision: Equatable {
        case accept
        case reject(reason: String)
    }

    private let shownAt: TimeInterval
    private(set) var lastCoveredAt: TimeInterval?
    private(set) var covered = false
    private var press: (cleanBefore: Bool, coveredDuring: Bool)?

    init(shownAt: TimeInterval) {
        self.shownAt = shownAt
    }

    /// One look at the panel.
    mutating func sample(at t: TimeInterval, covered isCovered: Bool) {
        covered = isCovered
        if isCovered {
            lastCoveredAt = t
            if press != nil { press?.coveredDuring = true }
        }
    }

    /// Whether the panel has been clean long enough for Allow to be switched on.
    func isClean(at t: TimeInterval, for seconds: TimeInterval = CoverGate.cleanSeconds) -> Bool {
        guard !covered else { return false }
        return t - max(shownAt, lastCoveredAt ?? -.infinity) >= seconds
    }

    /// The mouse went down. `covered` is a fresh check at that instant.
    mutating func mouseDown(at t: TimeInterval, covered isCovered: Bool, cleanFor seconds: TimeInterval = CoverGate.cleanSeconds) {
        let cleanBefore = !isCovered && isClean(at: t, for: seconds)
        sample(at: t, covered: isCovered)
        press = (cleanBefore, isCovered)
    }

    /// The mouse went up (the action fires). `covered` is a fresh check at that instant.
    mutating func mouseUp(at t: TimeInterval, covered isCovered: Bool) -> Decision {
        defer { press = nil; sample(at: t, covered: isCovered) }
        guard let p = press else { return .reject(reason: "no_mouse_down") }
        if !p.cleanBefore { return .reject(reason: "covered_before_down") }
        if p.coveredDuring { return .reject(reason: "covered_during_press") }
        if isCovered { return .reject(reason: "covered_at_up") }
        return .accept
    }
}

// MARK: - AppKit

/// Never becomes key or main: the app the person is typing in keeps the keyboard, and no key press
/// (Enter, Escape, Space) can reach the panel.
final class FloatingPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
    override func keyDown(with event: NSEvent) {}
    override func performKeyEquivalent(with event: NSEvent) -> Bool { false }
}

/// Stamps the moment the mouse goes down, before AppKit's own tracking loop starts, so the panel
/// knows when each press began. Used for Allow, Deny and the foreground box.
final class FirstClickButton: NSButton {
    var onMouseDown: (() -> Void)?
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        onMouseDown?()
        super.mouseDown(with: event)
    }
}

/// How many of the helper's windows (approvals and hand-overs) are open. The banner takes the AI's words off the screen before
/// one appears and shows none until all are closed. Main thread only.
enum HelperWindows {
    private(set) static var open = 0
    static var onChange: (() -> Void)?
    static func opened() { open += 1; onChange?() }
    static func closed() { open = max(0, open - 1); onChange?() }

    /// The window closed last. It takes about 0.2 s to fade; until the window server drops it, a lookup at a point under it
    /// reaches this app, which has nothing there any more, and the target underneath reads as gone.
    private static let lock = NSLock()
    private static var closing: Int?
    static func closes(_ number: Int) { lock.lock(); closing = number; lock.unlock() }

    /// Waits until that window is off the screen; false when it still is not after `limit`. Not on the main thread: the fade needs it.
    static func gone(within limit: TimeInterval = 1) -> Bool {
        lock.lock(); let number = closing; lock.unlock()
        guard let n = number else { return true }
        let end = ProcessInfo.processInfo.systemUptime + limit
        while listed(n) {
            if ProcessInfo.processInfo.systemUptime >= end { return false }
            usleep(10_000)
        }
        return true
    }

    /// A list that cannot be read says nothing: the window counts as still there.
    private static func listed(_ number: Int) -> Bool {
        guard let all = CGWindowListCopyWindowInfo([.optionOnScreenOnly], kCGNullWindowID) as? [[String: Any]] else { return true }
        return all.contains { ($0[kCGWindowNumber as String] as? NSNumber)?.intValue == number }
    }
}

final class ApprovalPanelController: NSObject, NSWindowDelegate {
    static let allowDelay: TimeInterval = 1.0

    private let model: PanelModel
    private let onResult: (PanelResult) -> Void
    private let onIgnored: (String) -> Void
    private var panel: FloatingPanel?
    private var allowButton: FirstClickButton?
    private var denyButton: FirstClickButton?
    private var foregroundBox: FirstClickButton?
    private var selectAllButton: FirstClickButton?
    /// The person's own choice in the foreground box, kept while Live covers it.
    private var foregroundChosen = false
    private var liveBox: FirstClickButton?
    private var freeBox: FirstClickButton?
    private var fullBox: FirstClickButton?
    private var denyTried = false
    private var minuteButtons: [FirstClickButton] = []
    private var grantSection: GrantSection?
    private var backgroundBox: FirstClickButton?
    /// The length the person chose for "don't ask each step"; 30 until a radio button is clicked.
    private var chosenMinutes = PanelDefaults.minutes
    private var coverLabel: NSTextField?
    private var gate = CoverGate(shownAt: .infinity)
    private var sampler: Timer?
    private var loggedCovered = false
    private var lastTransitionLog: TimeInterval = -.infinity
    private var finished = false
    /// 25 looks per second, also while a button's mouse tracking loop runs (common run-loop modes).
    static let sampleInterval: TimeInterval = 0.04

    private static var uptime: TimeInterval { ProcessInfo.processInfo.systemUptime }

    init(model: PanelModel, onResult: @escaping (PanelResult) -> Void, onIgnored: @escaping (String) -> Void) {
        self.model = model
        self.onResult = onResult
        self.onIgnored = onIgnored
    }

    func show() {
        let s = model.strings
        let width: CGFloat = 540

        func label(_ text: String, bold: Bool = false, size: CGFloat = 12) -> NSTextField {
            let f = NSTextField(wrappingLabelWithString: text)
            f.font = bold ? .boldSystemFont(ofSize: size) : .systemFont(ofSize: size)
            f.isSelectable = false
            f.preferredMaxLayoutWidth = width - 40
            return f
        }

        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 20, bottom: 16, right: 20)

        // Always laid out (clear when nothing covers the panel) so that nothing moves under the pointer.
        let cover = label(s.covered, bold: true)
        cover.textColor = .clear
        coverLabel = cover
        stack.addArrangedSubview(cover)
        stack.addArrangedSubview(label(model.kind == .handoff ? s.handoffTitle : (model.kind == .action ? s.actionTitle : s.title),
                                       bold: true, size: 14))
        for entry in model.actionLines {
            let l = label(entry.text, bold: !entry.hint, size: entry.hint ? 11 : 13)
            if entry.warn { l.textColor = .systemRed }
            if entry.hint { l.textColor = .secondaryLabelColor }
            stack.addArrangedSubview(l)
        }
        if let data = model.actionImage, let image = NSImage(data: data) {
            let view = NSImageView(image: image)
            view.imageScaling = .scaleProportionallyDown
            let maxW = width - 40, maxH: CGFloat = 300
            let ratio = image.size.width > 0 ? image.size.height / image.size.width : 0.6
            let w = min(maxW, image.size.width), h = min(maxH, w * ratio)
            view.widthAnchor.constraint(equalToConstant: h < w * ratio ? h / max(ratio, 0.01) : w).isActive = true
            view.heightAnchor.constraint(equalToConstant: h).isActive = true
            stack.addArrangedSubview(view)
        }
        for entry in model.factEntries {
            let l = label(entry.text)
            if entry.warn { l.textColor = .systemRed }
            stack.addArrangedSubview(l)
        }

        let saysTitle = label(s.aiSaysLabel, bold: true)
        let says = label(model.aiSays)
        let box = NSBox()
        box.boxType = .custom
        box.borderColor = .separatorColor
        box.fillColor = NSColor.controlBackgroundColor
        box.borderWidth = 1
        box.cornerRadius = 4
        box.titlePosition = .noTitle
        box.contentView = says
        box.contentViewMargins = NSSize(width: 8, height: 6)
        if model.kind != .action {
            stack.addArrangedSubview(saysTitle)
            stack.addArrangedSubview(box)
            box.widthAnchor.constraint(equalToConstant: width - 40).isActive = true
        }

        // The hand-over has one button, built on the same pieces and gated exactly like Allow: a hardware
        // click only (HardwareClick), a whole panel clean for a second before the press, during it and at the
        // release (CoverGate), sampled by the same 25 Hz timer. It shares `allowButton` with Allow.
        let row: NSStackView
        if model.kind == .handoff {
            stack.addArrangedSubview(label(s.handoffNote, size: 11))
            let back = FirstClickButton(title: s.handBack, target: self, action: #selector(handBackClicked))
            back.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
            back.keyEquivalent = ""
            back.bezelStyle = .rounded
            back.isEnabled = false
            allowButton = back
            row = NSStackView(views: [back])
        } else {
            let fg = FirstClickButton()
            fg.setButtonType(.switch)
            fg.title = s.foregroundBox
            fg.target = self
            fg.action = #selector(foregroundToggled)
            fg.state = .off
            fg.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
            foregroundBox = fg
            // room between what the AI wrote and the first control
            if model.kind == .approval, let last = stack.arrangedSubviews.last { stack.setCustomSpacing(14, after: last) }
            if model.kind == .approval && PanelDefaults.offersSelectAll(liveAsked: model.liveAsked, verified: model.verified) {
                let all = FirstClickButton(title: s.selectAll, target: self, action: #selector(selectAllClicked))
                all.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                all.keyEquivalent = ""
                all.bezelStyle = .rounded
                selectAllButton = all
                stack.addArrangedSubview(all)
            }
            if model.kind == .approval { stack.addArrangedSubview(fg) }
            if model.kind == .approval && model.liveAsked {
                // The live box is a control like the foreground box: a hardware click on a clean panel, or it is undone.
                let lv = FirstClickButton()
                lv.setButtonType(.switch)
                lv.title = s.liveBox
                lv.target = self
                lv.action = #selector(liveToggled)
                let ticked = PanelDefaults.ticked(liveAsked: model.liveAsked, verified: model.verified)
                lv.state = ticked ? .on : .off
                lv.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                liveBox = lv
                stack.addArrangedSubview(lv)
                let note = label(s.liveNote + (model.verified ? "" : " " + s.everyStepNote), size: 11)
                note.textColor = .systemRed
                stack.addArrangedSubview(note)
                if model.backgroundAsked {
                    // Background mode: less than live (no pointer, no keys, no picture), so it starts ticked as the AI asked.
                    let hs = GrantStrings.choose(languages: model.strings == .zhHant ? ["zh-Hant"] : ["en"])
                    let bg = FirstClickButton()
                    bg.setButtonType(.switch)
                    bg.title = hs.backgroundBox
                    bg.target = self
                    bg.action = #selector(backgroundToggled)
                    bg.state = .on
                    bg.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                    backgroundBox = bg
                    stack.addArrangedSubview(bg)
                    stack.addArrangedSubview(label(hs.backgroundNote, size: 11))
                }
                if model.verified {
                    // "Don't ask each step": a box and the lengths, each a control gated like the others (a hardware
                    // click on a clean panel, or it is undone). Counts only with the live box ticked too.
                    let fr = FirstClickButton()
                    fr.setButtonType(.switch)
                    fr.title = s.freeBox
                    fr.target = self
                    fr.action = #selector(freeToggled)
                    fr.state = PanelDefaults.freeTicked(liveAsked: model.liveAsked, verified: model.verified, namedApps: !model.apps.isEmpty) ? .on : .off
                    fr.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                    freeBox = fr
                    var row: [NSView] = [fr]
                    for m in Limits.freeRunMinutes {
                        let b = FirstClickButton()
                        b.setButtonType(.radio)
                        b.title = String(format: s.minutes, m)
                        b.tag = m
                        b.target = self
                        b.action = #selector(minutesClicked(_:))
                        b.state = m == chosenMinutes ? .on : .off
                        b.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                        minuteButtons.append(b)
                        row.append(b)
                    }
                    let line = NSStackView(views: row)
                    line.orientation = .horizontal
                    line.spacing = 10
                    stack.addArrangedSubview(line)
                    let fn = label(s.freeNote + (model.apps.isEmpty ? s.freeForAll : s.freeForListed), size: 11)
                    fn.textColor = .systemRed
                    stack.addArrangedSubview(fn)
                    // "Hand it all over": never ticked unless the person ticks it, gated like the other boxes.
                    let fb = FirstClickButton()
                    fb.setButtonType(.switch)
                    fb.title = s.fullBox
                    fb.target = self
                    fb.action = #selector(fullToggled)
                    fb.state = .off
                    fb.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
                    fullBox = fb
                    stack.addArrangedSubview(fb)
                    let fln = label(s.fullNote, size: 11)
                    fln.textColor = .systemRed
                    stack.addArrangedSubview(fln)
                    if model.grantOffered {
                        let section = GrantSection(strings: GrantStrings.choose(languages: model.strings == .zhHant ? ["zh-Hant"] : ["en"]),
                                                   accepts: { [weak self] c, n in self?.accepts(c, n) ?? false },
                                                   pressBegan: { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) },
                                                   onChange: { [weak self] in self?.boxesChanged() })
                        grantSection = section
                        if let last = stack.arrangedSubviews.last { stack.setCustomSpacing(12, after: last) }
                        for v in section.build(sites: model.grantSites, ignored: model.grantSitesIgnored, label: { label($0, size: $1) }) {
                            stack.addArrangedSubview(v)
                        }
                    }
                }
            }
            if model.kind == .approval { stack.addArrangedSubview(label(freeBox != nil ? s.durationFreeNote : s.durationNote, size: 11)) }

            let allow = FirstClickButton(title: s.allow, target: self, action: #selector(allowClicked))
            let deny = FirstClickButton(title: s.deny, target: self, action: #selector(denyClicked))
            allow.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: CoverGate.cleanSeconds) }
            // Deny is the safe answer: it only needs a panel that is not covered at the press, not a clean second before it.
            deny.onMouseDown = { [weak self] in self?.pressBegan(cleanFor: 0) }
            allow.keyEquivalent = ""
            deny.keyEquivalent = ""
            allow.bezelStyle = .rounded
            deny.bezelStyle = .rounded
            allow.isEnabled = false
            allowButton = allow
            denyButton = deny
            boxesChanged()
            row = NSStackView(views: [deny, allow])
        }
        row.orientation = .horizontal
        row.spacing = 12
        stack.addArrangedSubview(row)

        stack.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        let size = stack.fittingSize
        let height = max(size.height, 200)
        let p = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.titled, .closable, .nonactivatingPanel, .utilityWindow],
                              backing: .buffered, defer: false)
        p.title = "ShellBot Computer"
        p.isFloatingPanel = true
        p.level = .floating
        p.hidesOnDeactivate = false
        p.becomesKeyOnlyIfNeeded = true
        p.defaultButtonCell = nil
        p.delegate = self
        p.contentView = stack
        stack.frame = NSRect(x: 0, y: 0, width: width, height: height)
        p.setContentSize(NSSize(width: width, height: height))
        p.isReleasedWhenClosed = false
        center(p)
        HelperWindows.opened()               // before the window is seen: the banner drops the AI's words
        p.orderFrontRegardless()
        panel = p
        gate = CoverGate(shownAt: ApprovalPanelController.uptime)
        NSSound(named: NSSound.Name("Glass"))?.play()
        let timer = Timer(timeInterval: ApprovalPanelController.sampleInterval, repeats: true) { [weak self] _ in self?.sampleTick() }
        RunLoop.main.add(timer, forMode: .common)
        sampler = timer
        sampleTick()
    }

    /// One look at the whole panel: updates the gate, the red line, Allow, and the (rate-limited) log.
    private func sampleTick() {
        guard !finished else { return }
        let t = ApprovalPanelController.uptime
        let isCovered = coveredNow()
        gate.sample(at: t, covered: isCovered)
        coverLabel?.textColor = isCovered ? .systemRed : .clear
        allowButton?.isEnabled = gate.isClean(at: t)
        if isCovered != loggedCovered && t - lastTransitionLog >= 1 {
            loggedCovered = isCovered
            lastTransitionLog = t
            onIgnored(isCovered ? "panel_covered" : "panel_uncovered")
        }
    }

    private func pressBegan(cleanFor seconds: TimeInterval) {
        gate.mouseDown(at: ApprovalPanelController.uptime, covered: coveredNow(), cleanFor: seconds)
    }

    /// On the screen that holds the mouse cursor.
    private func center(_ p: NSPanel) {
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main ?? NSScreen.screens.first
        guard let frame = screen?.visibleFrame else { return }
        let size = p.frame.size
        p.setFrameOrigin(NSPoint(x: frame.midX - size.width / 2, y: frame.midY - size.height / 2 + frame.height / 6))
    }

    /// Only a hardware click counts. A click that an app posted (CGEventPost, accessibility,
    /// AppleScript) carries the sender's pid in the event; a real one carries 0. The event must
    /// also be a fresh left-mouse-up in this panel and inside the bounds of `control`, so a real
    /// click somewhere else in the panel cannot vouch for an accessibility press of a button.
    private func isHardwareClick(on control: NSView?) -> Bool {
        guard let control = control, let event = NSApp.currentEvent, let cg = event.cgEvent else { return false }
        return HardwareClick.isGenuine(
            isLeftMouseUp: event.type == .leftMouseUp, inThisPanel: event.window === panel,
            age: ProcessInfo.processInfo.systemUptime - event.timestamp, locationInWindow: event.locationInWindow,
            controlFrameInWindow: control.convert(control.bounds, to: nil),
            sourcePid: cg.getIntegerValueField(.eventSourceUnixProcessID))
    }

    /// Is the whole panel (not one control) hidden or partly covered? Not on screen, not visible to the
    /// window server, or any other program's window above it overlapping its frame, counts as covered.
    private func coveredNow() -> Bool {
        guard let panel = panel, panel.isVisible, panel.occlusionState.contains(.visible) else { return true }
        let primary = NSScreen.screens.first?.frame.height ?? 0
        let rect = PanelOcclusion.toCoreGraphics(appKitRect: panel.frame, primaryHeight: primary)
        let raw = CGWindowListCopyWindowInfo([.optionOnScreenAboveWindow], CGWindowID(panel.windowNumber)) as? [[String: Any]] ?? []
        let screens = NSScreen.screens.map { PanelOcclusion.toCoreGraphics(appKitRect: $0.frame, primaryHeight: primary) }
        let windows: [WindowInfo] = raw.compactMap { w in
            guard let pid = w[kCGWindowOwnerPID as String] as? Int,
                  let dict = w[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: dict) else { return nil }
            var buf = [CChar](repeating: 0, count: 4096)          // the owner's executable, from the kernel, not its name
            let path = proc_pidpath(Int32(pid), &buf, UInt32(buf.count)) > 0 ? String(cString: buf) : ""
            return WindowInfo(ownerPid: Int32(pid), alpha: (w[kCGWindowAlpha as String] as? Double) ?? 1, bounds: bounds,
                              systemScreenLayer: PanelOcclusion.isSystemScreenLayer(ownerPath: path, bounds: bounds, screens: screens))
        }
        return PanelOcclusion.blocked(windows: windows, control: rect, ownPid: getpid())
    }

    /// A press counts only if it is a hardware click on this control and the gate accepts the press
    /// (clean for a second before the down, clean during, clean at the up).
    private func accepts(_ control: NSView?, _ name: String) -> Bool {
        guard isHardwareClick(on: control) else { onIgnored("\(name)_click_not_hardware"); return false }
        switch gate.mouseUp(at: ApprovalPanelController.uptime, covered: coveredNow()) {
        case .accept: return true
        case .reject(let reason): onIgnored("\(name)_click_occluded:\(reason)"); return false
        }
    }

    /// The foreground box is a control like the buttons: a toggle that is not accepted is undone and
    /// logged, so only the person can tick it.
    @objc private func foregroundToggled() {
        guard !finished, let box = foregroundBox else { return }
        if accepts(box, "foreground") {
            foregroundChosen = box.state == .on
        }
        boxesChanged()
    }

    private var boxes: PanelBoxes {
        PanelBoxes(foreground: foregroundChosen, live: liveBox.map { $0.state == .on }, free: freeBox.map { $0.state == .on },
                   grant: grantSection.map { $0.boxes.grant }, kinds: grantSection?.boxes.kinds ?? [],
                   full: fullBox.map { $0.state == .on })
    }

    /// "Select all": ticks every box of this panel. A control like the others (a hardware click on a clean panel, or
    /// nothing happens), and it allows nothing by itself: Allow is still the person's own click.
    @objc private func selectAllClicked() {
        guard !finished, accepts(selectAllButton, "select_all") else { return }
        let all = boxes.selectingAll
        foregroundChosen = all.foreground
        liveBox?.state = all.live == true ? .on : .off
        freeBox?.state = all.free == true ? .on : .off
        grantSection?.apply(all)
        boxesChanged()
    }

    /// After any change of a box: the foreground box follows Live, "Select all" rests when nothing is left to tick, Allow says what it gives.
    private func boxesChanged() {
        let b = boxes
        foregroundBox?.state = b.foregroundShown ? .on : .off
        foregroundBox?.isEnabled = b.foregroundIsChoice
        grantSection?.setAvailable(b.grantAvailable)
        fullBox?.isEnabled = b.fullAvailable
        selectAllButton?.isEnabled = !b.allShown
        updateAllowTitle()
    }

    /// Allow says what it gives. It is the last control of its row, so a longer label moves nothing else.
    private func updateAllowTitle() {
        guard model.kind == .approval else { return }
        allowButton?.title = model.strings.allowTitle(live: liveBox?.state == .on, free: freeBox?.state == .on, minutes: chosenMinutes,
                                                      namedApps: !model.apps.isEmpty)
    }

    @objc private func liveToggled() {
        guard !finished, let box = liveBox else { return }
        if !accepts(box, "live") {
            box.state = (box.state == .on) ? .off : .on
        }
        boxesChanged()
    }

    @objc private func fullToggled() {
        guard !finished, let box = fullBox else { return }
        if !accepts(box, "full") { box.state = (box.state == .on) ? .off : .on }
        boxesChanged()
    }

    @objc private func backgroundToggled() {
        guard !finished, let box = backgroundBox else { return }
        if !accepts(box, "background") { box.state = (box.state == .on) ? .off : .on }
    }

    @objc private func freeToggled() {
        guard !finished, let box = freeBox else { return }
        if !accepts(box, "free") {
            box.state = (box.state == .on) ? .off : .on
        }
        boxesChanged()
    }

    /// A length is chosen only by an accepted click; otherwise the radio buttons go back to the last accepted one.
    @objc private func minutesClicked(_ sender: FirstClickButton) {
        guard !finished else { return }
        if accepts(sender, "minutes") && Limits.freeRunMinutes.contains(sender.tag) { chosenMinutes = sender.tag }
        for b in minuteButtons { b.state = b.tag == chosenMinutes ? .on : .off }
        updateAllowTitle()
    }

    @objc private func allowClicked() {
        guard !finished else { return }
        guard accepts(allowButton, "allow") else { return }
        if model.kind == .action {
            finish(.allow(foreground: false, live: false))
        } else {
            let live = liveBox?.state == .on
            let free = live && freeBox?.state == .on ? chosenMinutes : 0
            finish(.allow(foreground: foregroundChosen, live: live, freeMinutes: free, grant: free > 0 ? grantSection?.choice : nil,
                          background: live && backgroundBox?.state == .on,
                          fullTrust: free > 0 && fullBox?.state == .on && boxes.fullAvailable))
        }
    }

    @objc private func denyClicked() {
        guard !finished else { return }
        guard accepts(denyButton, "deny") else { denyTried = true; return }
        finish(.deny)
    }

    @objc private func handBackClicked() {
        guard !finished else { return }
        guard accepts(allowButton, "handback") else { return }
        finish(.handBack)
    }

    /// Closing the window is an answer of the same kind as the panel's safe one: a denial for an approval,
    /// handed back for a hand-over (the AI stays frozen no longer than the person wants).
    private var closeResult: PanelResult { model.kind == .handoff ? .handBack : .deny }

    func windowWillClose(_ notification: Notification) {
        if !finished { finish(closeResult) }
    }

    /// Closes the panel without a person's answer (timeout, stop key, sleep): a denial, or handed back.
    func dismiss() {
        if !finished { finish(closeResult) }
    }

    /// "Hand it all over": nobody answered this step's panel in time. On the main thread, once: an answer that came first stands.
    func closeUnanswered() {
        if !finished { finish(PanelResult.whenUnanswered(denyTried: denyTried)) }
    }

    private func finish(_ result: PanelResult) {
        finished = true
        sampler?.invalidate()
        sampler = nil
        panel?.delegate = nil
        if let p = panel { HelperWindows.closes(p.windowNumber) }
        panel?.orderOut(nil)
        panel?.close()
        if panel != nil { HelperWindows.closed() }
        panel = nil
        onResult(result)
    }
}
