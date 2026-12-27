import ApplicationServices
import Carbon.HIToolbox
import Foundation

// Live mode: which steps still ask the person while "don't ask each step" is on. Pure rules on what the helper read itself
// (the element, the focused field, the keys, the text); an AI can only add a question ("commit"), never take one away.
// Titles come from the app or the page, so a page can name a button as it likes: this list lowers the risk of a session
// the person allowed once, it is not a boundary. The audit log says what was pressed.

/// One element on the way up from the point that was hit: itself first, then its parents.
struct AXNodeInfo {
    let role: String
    let title: String
    var subrole: String = ""
    /// AXValue of a static text, else "".
    var text: String = ""
}

/// What a step acted on, for the audit log: never the text that was typed.
struct AuditTarget {
    static let titleLimit = 40
    let app: String?
    let role: String?
    let title: String?

    init(app: String?, hit: HitInfo?) {
        self.app = app
        role = hit.flatMap { $0.role.isEmpty ? nil : $0.role }
        // A bare text on a page may be what someone typed there: only its role is written.
        title = hit.flatMap { $0.title.isEmpty || $0.fromText ? nil : PanelModel.sanitize($0.title, limit: AuditTarget.titleLimit) }
    }
}

extension LiveRules {
    // MARK: what a click presses

    static let textEntry: Set<String> = ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"]
    static let climbStops: Set<String> = ["AXWebArea", "AXWindow", "AXApplication"]
    static let climbLimit = 8
    /// A bare text no longer than this may be a button's label; a longer one is reading matter.
    static let labelLimit = 40

    /// The element a click presses: the hit itself, or the control it is part of (a web button's inner text has no name of
    /// its own). In a field: the field. No control around it: the hit, named by its own short text when it is one.
    /// `inner`: the other names under the control's own, which a control's name must not hide (an icon "Delete" in a link
    /// "repo"). None in a field: what is inside is what was typed there.
    static func pressed(_ chain: [AXNodeInfo]) -> (role: String, title: String, subrole: String, fromText: Bool, inner: [String]) {
        guard let own = chain.first else { return ("", "", "", false, []) }
        if let i = chain.firstIndex(where: { pressable.contains($0.role) || textEntry.contains($0.role) }) {
            let c = chain[i]
            if textEntry.contains(c.role) { return (c.role, c.title, c.subrole, false, []) }
            let title = c.title.isEmpty ? label(own) : c.title
            return (c.role, title, c.subrole, false, chain[..<i].map(label).filter { !$0.isEmpty && $0 != title })
        }
        if !own.title.isEmpty { return (own.role, own.title, own.subrole, false, []) }
        let t = label(own)
        return (own.role, t, own.subrole, !t.isEmpty, [])
    }

    /// The tier of a step on `hit`: every name it goes by is judged, and the strictest answer counts.
    static func tier(action: Action, category: Category, hit: HitInfo?, keys: String?, commit: Bool, verified: Bool, free: Bool = false) -> Tier {
        (hit?.names ?? [nil]).map {
            tier(action: action, category: category, role: hit?.role, title: $0, keys: keys, commit: commit, verified: verified, free: free)
        }.max() ?? .L3
    }

    private static func label(_ n: AXNodeInfo) -> String {
        if !n.title.isEmpty { return n.title }
        let t = n.text.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.count <= labelLimit ? t : ""
    }

    // MARK: the session's apps

    /// "Don't ask each step" covers the apps the window listed; a session that listed none covers the whole computer, and
    /// its window says so.
    static func inScope(bundleID: String?, apps: [String]) -> Bool {
        guard !apps.isEmpty else { return true }
        guard let id = bundleID?.lowercased() else { return false }
        return apps.contains { $0.lowercased() == id }
    }

    // MARK: titles, keys and the step's own flag

    /// The steps that still ask the person while "don't ask each step" is on: the irreversible ones. A title that
    /// sends, deletes or pays; a key that commits (cmd+Enter, cmd+delete, cmd+q, Enter in a chat); a key that closes
    /// (cmd+w, maybe unsaved); Enter in a terminal, script tool or AI app (a command; the AI's tab has its own shell);
    /// the AI's own commit flag (also set for a window's close button and a drop on the Trash). The same rule as reasons
    /// for a grant: askReasons.
    static func stillAsksWhenFree(category: Category, role: String?, title: String?, keys: String?, commit: Bool) -> Bool {
        // Terminals, script tools, launchers, editors with a terminal and AI apps: every step still asks.
        if category == .powerTool { return true }
        return commit || CommitRules.titleIsCommit(title) || CommitRules.keysAreCommit(keys, category: category)
            || closesOrDeletes(keys) || titleCloses(title) || titleGrants(role: role, title: title) || CommitRules.endsAccount(title)
            || titleShares(role: role, title: title) || titleMakesKey(role: role, title: title)
            || sendsMail(keys, category: category) || opensDevTools(keys: keys, title: title, category: category)
            || pastesInBrowser(keys: keys, role: role, title: title, category: category)
    }

    /// Why a step asks while steps are not asked one by one, from the app's kind, one name of the target and the keys. Each
    /// reason says what a grant must hold to cover it (AskReason.needs). Empty exactly when stillAsksWhenFree says no for
    /// this name (commit aside): the self-test checks the two agree.
    static func askReasons(category: Category, role: String?, title: String?, keys: String?) -> Set<AskReason> {
        var r: Set<AskReason> = []
        // Terminals, script tools, launchers, editors with a terminal and AI apps: every step still asks. Enter is not
        // the only way to run something there (ctrl+m, ctrl+j, a pasted line break, a Run button), and the AI's own tab
        // already has a shell.
        if category == .powerTool { r.insert(.powerTool) }
        r.formUnion(titleReasons(role: role, title: title, keys: keys, category: category))
        if let k = keys, CommitRules.keysAreCommit(k, category: category) || closesOrDeletes(k) { r.insert(keyReason(k)) }
        if sendsMail(keys, category: category) { r.insert(.mailSend) }
        // developer tools and a paste in a browser by their keys alone (F12, cmd+option+i, cmd+v)
        if opensDevTools(keys: keys, title: title, category: category) { r.insert(.devTools) }
        if pastesInBrowser(keys: keys, role: role, title: title, category: category) { r.insert(.paste) }
        return r
    }

    /// The reasons in one name. Money words win over everything (「送出訂單」 pays); a name with two kinds in it asks.
    static func titleReasons(role: String?, title: String?, keys: String?, category: Category) -> Set<AskReason> {
        guard let t = title, !t.isEmpty else { return [] }
        var r: Set<AskReason> = []
        if CommitRules.titleIsCommit(t) {
            if GrantRules.has(t, GrantRules.sendWords) { r.insert(.sendTitle) }
            if GrantRules.has(t, GrantRules.deleteWords) { r.insert(.deleteTitle) }
            // a money word, or (should the lists ever drift apart) an important word in neither list: no kind
            if GrantRules.has(t, GrantRules.moneyWords) || CommitRules.hasWholeWord(t) || r.isEmpty { r.insert(.moneyTitle) }
        }
        if titleCloses(t) || menuItemClosesOrDeletes(role: role, title: t) {
            // a closing word left once the plain close and delete phrases are taken out (quit, erase, empty, clear, log out,
            // reset ...) is no kind; so is a closing title with neither of them
            var rest = t.lowercased()
            for w in GrantRules.closeWords + GrantRules.deleteWords { rest = rest.replacingOccurrences(of: w, with: " ") }
            if closingMenuWords.contains(where: { rest.contains($0) }) { r.insert(.closingOther) }
            else if GrantRules.has(t, GrantRules.closeWords) { r.insert(.closeTitle) }
            else if GrantRules.has(t, GrantRules.deleteWords) { r.insert(.deleteTitle) }
            else { r.insert(.closingOther) }
        }
        if titleGrants(role: role, title: t) {
            let others = grantingWords.filter { !GrantRules.publishWords.contains($0) }
            let consent = role == "AXButton" && (!words(t).isDisjoint(with: consentWords) || has(t, consentWordsCJK))
            r.insert(has(t, others) || consent ? .grantTitle : .publishTitle)
        }
        if titleShares(role: role, title: t) { r.insert(.sharesTitle) }
        if titleMakesKey(role: role, title: t) { r.insert(.makesKey) }
        if opensDevTools(keys: keys, title: t, category: category) { r.insert(.devTools) }
        if pastesInBrowser(keys: keys, role: role, title: t, category: category) { r.insert(.paste) }
        // a delete that cannot be undone, in a name that asks anyway: no grant covers it; nor an account, a subscription or a
        // repository that ends, which asks whatever else the name says
        if !r.isEmpty && GrantRules.has(t, GrantRules.permanentWords) { r.insert(.permanent) }
        if CommitRules.endsAccount(t) { r.insert(.permanent) }
        if GrantRules.kinds(r).count > 1 { r.insert(.mixedTitle) }
        return r
    }

    /// A committing or closing key. Only the plain ones are a kind: cmd+Enter (and Enter in a chat) sends, cmd+delete
    /// deletes, cmd+w and cmd+q close. With shift, option or control (cmd+option+delete deletes at once, cmd+shift+delete
    /// empties the Trash, cmd+shift+q logs out) no grant covers it.
    static func keyReason(_ k: String) -> AskReason {
        guard let (flags, _) = parseCombo(k) else { return .otherKey }
        let mods = flags.intersection([.maskCommand, .maskShift, .maskControl, .maskAlternate])
        let (cmd, key) = CommitRules.parseKeys(k)
        if CommitRules.isEnter(k) { return mods.isSubset(of: [.maskCommand, .maskShift]) ? .sendKey : .otherKey }
        guard cmd, mods == [.maskCommand] else { return .otherKey }
        if CommitRules.deleteNames.contains(key) { return .deleteKey }
        if key == "w" { return .closeKey }
        if key == "q" { return .quitKey }
        return .otherKey
    }

    /// Every reason of one step from the target's names (each name of what is hit and of where a drag lands), the keys and
    /// the apps' kinds, plus the unverified AI. BrokerLive adds what it read (the AI's flag, the close button, the Trash, a
    /// password field ...). In a free run the step asks exactly when the set is not empty.
    static func stepReasons(category: Category, hit: HitInfo?, keys: String?, dropCategory: Category?, dropHit: HitInfo?,
                            verified: Bool) -> Set<AskReason> {
        var r: Set<AskReason> = verified ? [] : [.unverified]
        for name in hit?.names ?? [nil] {
            r.formUnion(askReasons(category: category, role: hit?.role, title: name, keys: keys))
            if menuItemClosesOrDeletes(role: hit?.role, title: name) {
                r.formUnion(titleReasons(role: hit?.role, title: name, keys: keys, category: category))
            }
        }
        if let dc = dropCategory {
            for name in dropHit?.names ?? [nil] {
                r.formUnion(askReasons(category: dc, role: dropHit?.role, title: name, keys: nil))
            }
        }
        return r
    }

    /// The words of a title, English only: whole words, so "keyboard" is not a key and "disallow" does not allow.
    static func words(_ title: String?) -> Set<String> {
        Set((title ?? "").lowercased().split { !($0.isASCII && ($0.isLetter || $0.isNumber)) }.map(String.init))
    }

    private static func has(_ title: String?, _ list: [String]) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return list.contains { t.contains($0) }
    }

    /// Titles that make something public, hand out access or void a key. A false positive costs one approval.
    static let grantingWords: [String] = [
        "publish", "authorize", "authorise", "approve", "revoke", "regenerate",
        "發布", "發佈", "授權", "核准", "簽核", "撤銷", "重新產生",
        "发布", "授权", "批准", "撤销", "重新生成",
        "公開", "承認", "許可", "取り消", "再生成",
        // Letting people in gives access (12/24 review, second round): no grant covers it, whatever the role of the control.
        "invite", "add collaborator", "add people", "add member", "add user", "add team member",
        "邀請", "新增成員", "新增協作者", "加入成員", "新增使用者", "邀请", "添加成员", "添加协作者", "添加用户",
        "招待", "メンバーを追加", "ユーザーを追加",
        // Changing who may do what, and taking people out (12/24 review, third round): roles, admins, ownership, access, teams.
        // Removing a member is access, not a delete: no grant covers it.
        "make admin", "change role", "manage access", "add to team", "add a collaborator", "transfer ownership",
        "remove member", "remove collaborator", "remove user", "remove from team",
        "設為管理員", "變更權限", "變更角色", "移轉擁有權", "轉移擁有權", "授予存取權", "加入協作者",
        "移除成員", "移除協作者", "移除使用者",
        "设为管理员", "变更权限", "更改角色", "转移所有权", "授予访问权", "移除成员", "移除协作者", "移除用户",
        "管理者にする", "権限を変更", "所有権を移転", "アクセスを管理", "メンバーを削除",
        // Missed words (12/24 review, later): access by other words (the consent words alone count on a button only), ownership in
        // its traditional form, promoting, taking people out of an organization, and deleting a member or a user: that asked as a
        // delete, but it is access.
        "grant access", "allow access", "允許存取", "允许访问", "轉移所有權", "移轉所有權",
        "promote to admin", "promote to owner", "make owner", "升級為管理員", "升级为管理员", "設為擁有者", "设为所有者", "设为拥有者",
        "踢出", "移出成員", "移出成员", "從組織移除", "從組織中移除", "从组织移除", "从组织中移除",
        "delete member", "delete user", "remove from org", "刪除成員", "删除成员",
    ]
    /// Consent words, on a button only (in running text they are everywhere): an OAuth page, a permission question.
    static let consentWords: Set<String> = ["grant", "allow"]
    static let consentWordsCJK: [String] = ["允許", "同意", "允许"]

    static func titleGrants(role: String?, title: String?) -> Bool {
        if has(title, grantingWords) { return true }
        return role == "AXButton" && (!words(title).isDisjoint(with: consentWords) || has(title, consentWordsCJK))
    }

    /// Who can see it, who is let in, and what goes live: a button or a menu item (a link or a tab only opens a page).
    static let sharingWords: Set<String> = ["merge", "deploy"]
    static let sharingPhrases: [String] = ["make public", "change visibility", "設為公開", "变为公开", "设为公开",
                                           "合併", "合并", "マージ", "部署", "デプロイ"]

    static func titleShares(role: String?, title: String?) -> Bool {
        guard role == "AXButton" || role == "AXMenuItem" else { return false }
        return !words(title).isDisjoint(with: sharingWords) || has(title, sharingPhrases)
    }

    /// A title that makes a key or a token ("Generate token", "Create key", 「新增權杖」): a word for making and a word for
    /// the thing. A control that only opens a menu makes nothing.
    static let makingWords: Set<String> = ["generate", "create", "new", "add", "issue", "make", "rotate", "roll", "renew"]
    static let keyWords: Set<String> = ["token", "tokens", "key", "keys", "apikey", "secret", "secrets", "credential", "credentials", "passkey"]
    static let makingWordsCJK: [String] = ["產生", "建立", "新增", "生成", "製作", "輪替", "创建", "新建", "添加", "作成", "発行", "追加"]
    static let keyWordsCJK: [String] = ["權杖", "金鑰", "密鑰", "憑證", "令牌", "密钥", "凭证", "凭据", "トークン", "キー", "シークレット"]
    static let menuOpeners: Set<String> = ["AXPopUpButton", "AXMenuButton", "AXDisclosureTriangle"]

    static func titleMakesKey(role: String?, title: String?) -> Bool {
        guard !menuOpeners.contains(role ?? "") else { return false }
        let w = words(title)
        return (!w.isDisjoint(with: makingWords) || has(title, makingWordsCJK)) && (!w.isDisjoint(with: keyWords) || has(title, keyWordsCJK))
    }

    /// Mail's own "send" key, cmd+shift+D.
    static func sendsMail(_ keys: String?, category: Category) -> Bool {
        guard category == .communication, let k = keys, let (flags, code) = parseCombo(k) else { return false }
        return Int(code) == kVK_ANSI_D && flags.contains(.maskCommand) && flags.contains(.maskShift)
    }

    /// A key that deletes (`deletingKey`) in a mail or chat app where the focus is not a text field: in a list there (the mails, the
    /// conversations) it deletes what is selected, as cmd+delete does. In a text field it is typing. A focus that cannot be read
    /// counts (fail closed). Other kinds of app are not changed: in Finder cmd+delete is what trashes (12/24 review).
    static func deleteKeyInList(category: Category, keys: String?, focused: HitInfo?, editors: Set<String> = measuredEditors) -> Bool {
        category == .communication && deletingKey(keys) && !takesText(focused, editors: editors)
    }

    /// Delete and Forward Delete, with any modifiers, and the keys macOS takes for them: ctrl+h, ctrl+d and ctrl+k (to the end of
    /// the line), with any further modifiers.
    static func deletingKey(_ keys: String?) -> Bool {
        guard let k = keys, let (flags, code) = parseCombo(k) else { return false }
        if [kVK_Delete, kVK_ForwardDelete].contains(Int(code)) { return true }
        return flags.contains(.maskControl) && [kVK_ANSI_H, kVK_ANSI_D, kVK_ANSI_K].contains(Int(code))
    }

    /// Mail and chat apps (bundle ids, lowercased) in which a real Mac showed that the message being written is an editable web area
    /// and the one being read is not. Empty: none was measured yet, so Delete in any web area there asks.
    static let measuredEditors: Set<String> = []

    /// The focus takes keys as text: a text field, or in a measured app a web area that can be edited (a message being written).
    static func takesText(_ f: HitInfo?, editors: Set<String> = measuredEditors) -> Bool {
        guard let f = f else { return false }
        if textEntry.contains(f.role) { return true }
        return f.role == "AXWebArea" && f.editable && editors.contains(f.bundleID?.lowercased() ?? "")
    }

    /// A role as macOS writes them ("AXWebArea"). The app names its own roles, so any other string is not passed to an AI.
    static func isRole(_ s: String) -> Bool { s.range(of: "\\AAX[A-Za-z0-9]{1,40}\\z", options: .regularExpression) != nil }

    /// Can this web area be edited? `settable`: whether its value can be set, nil when that could not be read, which counts as no.
    /// Not told by whether its text can be selected: that is so on pages that are only read.
    static func editableArea(role: String, settable: Bool?) -> Bool { role == "AXWebArea" && settable == true }

    /// A paste in a browser: what is on the clipboard was never shown to the helper, and a page reads it the moment it lands. A
    /// key copied from one page could leave with it. An AI types or uses set_text, so this asks seldom.
    static func pastesInBrowser(keys: String?, role: String?, title: String?, category: Category) -> Bool {
        guard category == .browser else { return false }
        if role == "AXMenuItem" && (words(title).contains("paste") || has(title, ["貼上", "粘贴", "ペースト", "貼り付け"])) { return true }
        guard let k = keys, let (flags, code) = parseCombo(k) else { return false }
        return Int(code) == kVK_ANSI_V && flags.contains(.maskCommand)
    }

    /// A browser's developer tools: their console runs any code in the page, signed in as the person.
    static let devToolsTitles: [String] = ["developer tools", "javascript console", "inspect element", "web inspector",
                                           "開發人員工具", "開發者工具", "檢查元素", "开发者工具", "检查元素", "デベロッパー ツール", "デベロッパーツール"]

    static func opensDevTools(keys: String?, title: String?, category: Category) -> Bool {
        guard category == .browser else { return false }
        if has(title, devToolsTitles) || ["inspect", "檢查", "检查", "検証"].contains((title ?? "").lowercased()) { return true }
        guard let k = keys, let (flags, code) = parseCombo(k) else { return false }
        if Int(code) == kVK_F12 { return true }
        guard flags.contains(.maskCommand) else { return false }
        return (flags.contains(.maskAlternate) && [kVK_ANSI_I, kVK_ANSI_J, kVK_ANSI_C, kVK_ANSI_K, kVK_ANSI_E].contains(Int(code)))
            || (flags.contains(.maskShift) && [kVK_ANSI_C, kVK_ANSI_J].contains(Int(code)))
    }

    /// Signing in to another service with Google, GitHub or Microsoft: "Continue" there hands out access. Only when the page's
    /// address can be read and is one of theirs; everywhere else "Continue" is an ordinary button.
    static func isConsentPage(_ url: String) -> Bool {
        guard let c = URLComponents(string: url), c.scheme?.lowercased() == "https", let host = c.host?.lowercased() else { return false }
        if ["accounts.google.com", "login.microsoftonline.com", "login.live.com"].contains(host) { return true }
        return host == "github.com" && (c.path.hasPrefix("/login/oauth") || c.path.hasPrefix("/login/device"))
    }

    static let continueWords: Set<String> = ["continue", "accept"]
    static let continueWordsCJK: [String] = ["繼續", "接受", "继续", "続行"]

    static func continues(role: String?, title: String?) -> Bool {
        pressable.contains(role ?? "") && (!words(title).isDisjoint(with: continueWords) || has(title, continueWordsCJK))
    }

    // MARK: typing

    /// Keys and tokens by the way they start (GitHub, GitLab, OpenAI/Anthropic/Stripe, Slack, AWS, Google, npm, Hugging Face,
    /// a JWT, a private key), whatever stands before them ("%3Dghp_…"). Only "sk-" and "sk_test_" also end words (task-,
    /// risk-): a short one counts at the start of a word or after a %-escape. Typed or put in anywhere, in any app, it asks.
    /// One typed in several pieces is not recognised.
    private static let secretPattern = try? NSRegularExpression(pattern:
        "((?<![A-Za-z0-9])|(?<=%[0-9A-Fa-f]{2}))(sk-[A-Za-z0-9_-]{16,}|[sr]k_(live|test)_[A-Za-z0-9]{10,})"
        + "|(sk-(proj|ant|svcacct|admin)-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{20,}|[sr]k_(live|test)_[A-Za-z0-9]{20,}"
        + "|github_pat_[A-Za-z0-9_]{10,}|gh[opsur]_[A-Za-z0-9]{10,}|glpat-[A-Za-z0-9_-]{10,}|xox[abeprs]-[A-Za-z0-9-]{10,}|A[KS]IA[A-Z0-9]{12,}|AIza[A-Za-z0-9_-]{20,}"
        + "|ya29\\.[A-Za-z0-9_-]{10,}|npm_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{16,})|-----BEGIN [A-Z ]*PRIVATE KEY")

    static func looksLikeSecret(_ text: String?) -> Bool {
        guard let t = text, !t.isEmpty else { return false }
        guard let re = secretPattern else { return true }
        return re.firstMatch(in: t, range: NSRange(t.startIndex..., in: t)) != nil
    }

    /// What `type` takes: visible characters, Tab and line breaks ("\n", "\r", "\r\n"). The other control characters (C0, DEL, C1)
    /// and the characters AppKit reads as function keys (U+F700 to U+F8FF: the arrows, F1 to F35, Delete ...) are keys, and a key
    /// typed as text would skip the questions mac_key asks (the F12 character in a browser: 12/24 review). They are refused.
    static func typable(_ text: String) -> Bool {
        !text.unicodeScalars.contains { s in
            let v = s.value
            return (v < 0x20 && v != 0x09 && v != 0x0A && v != 0x0D) || (0x7F...0x9F).contains(v) || (0xF700...0xF8FF).contains(v)
        }
    }

    /// Characters that act as Enter when typed.
    static func isBreak(_ s: Unicode.Scalar) -> Bool { [0x03, 0x0A, 0x0B, 0x0C, 0x0D, 0x85, 0x2028, 0x2029].contains(s.value) }

    static func typesEnter(_ text: String) -> Bool { text.unicodeScalars.contains(where: isBreak) }

    /// Text that leaves the field it starts in: a Tab, or a break that is not its last character ("\r\n" at the end is one).
    /// What the rest lands in was never looked at.
    static func typesOnward(_ text: String) -> Bool { text.unicodeScalars.contains { $0.value == 0x09 } || goesOnAfterBreak(text) }

    /// A break (any character of `isBreak`) that is not the text's last character; "\r\n" at the end is one.
    static func goesOnAfterBreak(_ text: String) -> Bool {
        var t = Array(text.unicodeScalars)
        if t.last?.value == 0x0A, t.dropLast().last?.value == 0x0D { t.removeLast() }
        return t.dropLast().contains(where: isBreak)
    }

    /// Enter in a web page may send what was typed: a chat or mail page is a browser to the helper, not a chat app. It asks
    /// unless the focus is known to be a one-line field (search, address bar, a form's field) or a control whose own title
    /// decides. A one-line field that names itself a message box asks too. A focus that cannot be read asks (fail closed).
    /// This is about Enter only; LiveRules.cannotRead covers the other keys, typing and clicks.
    static let oneLineFields: Set<String> = ["AXTextField", "AXComboBox", "AXSearchField"]
    static let messageWords: [String] = ["message", "reply", "comment", "chat", "訊息", "留言", "回覆", "評論", "聊天",
                                         "消息", "回复", "评论", "メッセージ", "返信", "コメント"]

    static func enterMaySend(category: Category, keys: String?, typed: String?, focused: HitInfo?) -> Bool {
        guard category == .browser else { return false }
        if let t = typed, typesOnward(t) { return true }
        guard CommitRules.isEnter(keys) else { return false }
        guard let f = focused else { return true }
        if pressable.contains(f.role) { return false }
        return !oneLineFields.contains(f.role) || has(f.title, messageWords)
    }

    /// Enter in a page's one-line field submits its form (a login, a comment, an order). Only the address bar and a search field
    /// just go somewhere. In a plain free run it does not ask (12/24 review, a later batch); in a session a grant opened or
    /// covers it counts as "send", which in a browser only a listed site lets run.
    static let navigationFieldTitles: [String] = ["address and search bar", "網址與搜尋列", "地址和搜索栏", "アドレス検索バー"]

    static func enterSubmits(category: Category, keys: String?, typed: String?, focused: HitInfo?) -> Bool {
        guard category == .browser, let f = focused, f.role == "AXTextField", f.subrole != "AXSearchField" else { return false }
        if has(f.title, navigationFieldTitles) { return false }
        if CommitRules.isEnter(keys) { return true }
        if let t = typed, let last = t.unicodeScalars.last, isBreak(last) { return true }
        return false
    }

    /// A browser's number box is an AXIncrementor and a field with suggestions an AXComboBox: Enter submits the form from
    /// both, so a payment or card name on one counts too. A typed line break reaches this as keys "enter".
    static func enterInValueBox(category: Category, keys: String?, focused: HitInfo?) -> Bool {
        guard category == .browser, let f = focused, ["AXIncrementor", "AXComboBox"].contains(f.role),
              f.subrole != "AXSearchField", !has(f.title, navigationFieldTitles) else { return false }
        return CommitRules.isEnter(keys)
    }

    /// Typing into a password field. Moving on from it (Tab, Enter, Escape, the arrows) is not typing.
    static func typesPassword(keys: String?, typed: String?, focused: HitInfo?) -> Bool {
        guard focused?.subrole == "AXSecureTextField" else { return false }
        if typed != nil { return true }
        guard let k = keys, let (_, code) = parseCombo(k) else { return false }
        return ![kVK_Tab, kVK_Return, kVK_Escape, kVK_LeftArrow, kVK_RightArrow, kVK_UpArrow, kVK_DownArrow].contains(Int(code))
    }

    /// An address that runs code instead of opening a page. Browsers skip blanks and control characters in front of it.
    static func isScriptURL(_ text: String) -> Bool {
        let t = String(String.UnicodeScalarView(text.unicodeScalars.filter { $0.value > 0x20 })).lowercased()
        return ["javascript:", "data:", "vbscript:"].contains { t.hasPrefix($0) }
    }

    /// Such an address typed or put into a browser's one-line field (or a focus that cannot be read), whole or on top of
    /// what is there, or already there when Enter goes to it.
    static func runsScriptURL(category: Category, keys: String?, typed: String?, focused: HitInfo?) -> Bool {
        guard category == .browser, focused?.role != "AXTextArea" else { return false }
        let head = focused?.valueHead ?? ""
        if let t = typed { return isScriptURL(t) || isScriptURL(head + t) }
        return CommitRules.isEnter(keys) && isScriptURL(head)
    }
}


/// "Hand it all over" (Session.fullTrust): what becomes of a step that would ask. Most run; a few show a panel that goes on by
/// itself after `seconds`; one that pays or moves money shows a panel and is skipped after them.
enum FullTrust {
    enum Outcome: Equatable {
        /// runs at once, no panel
        case runs
        /// a panel; without an answer in `seconds` the step goes on
        case goesOn
        /// a panel; without an answer in `seconds` the step is skipped (not done), and the person's phone is told
        case money
    }

    static let seconds = 10
    /// Money words full trust adds to GrantRules.moneyWords (a bid, a debit), and the names of a card's fields: Enter in one
    /// of these, or in a field named with a money word, submits a payment (it asks in any free run).
    static let moreMoneyWords = ["下標", "扣繳", "扣款"]
    static let cardWords = ["卡號", "信用卡", "安全碼", "有效期限", "cvv", "cvc", "card number", "security code", "expiry", "expiration"]
    static func paysField(_ names: [String?]) -> Bool {
        names.contains { GrantRules.has($0, GrantRules.moneyWords) || GrantRules.has($0, moreMoneyWords) || GrantRules.has($0, cardWords) }
    }

    /// `names`: every name of the target (and of where a drag ends). `pays`: the AI said the step pays.
    static func outcome(reasons: Set<AskReason>, names: [String?], pays: Bool = false) -> Outcome {
        if pays || reasons.contains(.moneyTitle)
            || names.contains(where: { GrantRules.has($0, GrantRules.moneyWords) || GrantRules.has($0, moreMoneyWords) || CommitRules.hasWholeWord($0) }) {
            return .money
        }
        if reasons.isEmpty { return .goesOn }       // it asks for something no reason names: not run unseen
        return reasons.contains(where: pauses) ? .goesOn : .runs
    }

    /// Does this reason still show a panel? Every reason is named, no default: a new reason must say.
    static func pauses(_ r: AskReason) -> Bool {
        switch r {
        case .deleteTitle, .deleteKey, .trashDrop, .permanent, .closeTitle, .closeKey, .quitKey, .closeButton, .closingOther,
             .mixedTitle, .moneyTitle, .aiMarked, .publishTitle, .sharesTitle, .grantTitle, .makesKey, .password, .secret,
             .consent, .scriptURL, .devTools:
            return true
        case .sendTitle, .sendKey, .mailSend, .webSend, .formEnter, .textAfterBreak, .powerTool, .paste, .otherKey,
             .unverified, .unread, .cannotRead, .outside, .browserUnmeasured:
            return false
        }
    }
}
