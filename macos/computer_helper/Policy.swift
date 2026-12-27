import Foundation

// Pure policy logic: tiers, rate limits, session matching and the approval state machine.
// No AppKit here, and every time-dependent rule reads an injected clock, so the unit tests
// can step through minutes in microseconds.

// MARK: - Tiers

enum Tier: Int, Comparable, CustomStringConvertible {
    case L0, L1, L2, L2F, L3

    static func < (a: Tier, b: Tier) -> Bool { a.rawValue < b.rawValue }

    var description: String {
        switch self {
        case .L0: return "L0"
        case .L1: return "L1"
        case .L2: return "L2"
        case .L2F: return "L2F"
        case .L3: return "L3"
        }
    }
}

enum Mode: String {
    case background
    case foreground
}

/// What kind of thing a request does. A read never changes anything; an element action goes
/// through the accessibility tree; a key action sends keys to one program; a coordinate action goes through the window server and is
/// foreground-only.
enum Action {
    case read
    case element
    case key
    case coordinate
}

enum Category: String {
    case general
    case communication
    case browser
    case finance
    case fileManager = "file_manager"
    case powerTool = "power_tool"     // terminals, script tools, launchers, editors with a terminal, other AI apps
}

enum CommitRules {
    /// Words in an element title that make the action an important one. Lowercase; matched as a
    /// substring of the lowercased title. English, Traditional Chinese (a few Simplified forms),
    /// Japanese. A false positive costs one extra approval; a miss costs a sent message.
    static let words: [String] = [
        // English
        "send", "submit", "delete", "remove", "pay", "buy", "purchase", "transfer",
        "confirm order", "place order", "checkout", "check out",
        // Traditional Chinese
        "送出", "寄出", "傳送", "發送", "刪除", "移除", "付款", "購買", "轉帳", "確認訂單", "結帳",
        // Simplified Chinese
        "发送", "删除", "购买", "转账", "确认订单",
        // Japanese
        "送信", "削除", "購入", "支払", "注文を確定",
        // Money that leaves without the word "pay" (12/24 review: free run clicked these in Chrome): orders, subscriptions,
        // donations, transfers, top-ups. "Unsubscribe" asks too; a false positive costs one approval.
        "order now", "pre-order", "preorder", "subscribe", "donate", "top up", "top-up", "add funds",
        "下單", "訂購", "訂閱", "訂單", "匯款", "儲值", "加值", "捐款", "贊助",
        "下单", "订购", "订阅", "订单", "汇款", "储值", "充值", "赞助",
        "注文する", "購読", "寄付", "送金", "チャージ",
        // More money that leaves (12/24 review, second round): renewals, upgrades, withdrawals, subscriptions to funds,
        // charges, bookings, trials that turn into a charge, bids, sending money.
        "renew", "upgrade", "withdraw", "redeem", "book now", "free trial", "place bid", "send money",
        "續訂", "續費", "升級", "提領", "提款", "提現", "申購", "贖回", "認購", "扣款", "刷卡", "預訂", "訂房", "出價",
        "续订", "续费", "升级", "提现", "申购", "赎回", "认购", "预订", "订房", "出价",
        "アップグレード", "今すぐ予約", "予約する", "入札", "引き出",
        // A free trial in Chinese, Japanese and Korean, as "free trial" in English: it turns into a charge.
        "免費試用", "免費體驗", "免费试用", "免费体验", "無料体験", "無料トライアル", "무료 체험", "무료체험", "무료 평가판", "무료평가판",
        // Changing the plan moves money: an upgrade charges, a downgrade may too (12/24 review, later). Here, not with the account
        // words: it asks in every mode, as the other money words do; nothing ends.
        "change your plan", "change plan", "change my plan", "變更方案", "更改方案", "变更方案", "更改套餐", "プランを変更", "プラン変更",
    ]
    /// Short money words matched as whole words only: as substrings they are in "current", "parent" and "forbidden".
    static let wholeWords: Set<String> = ["rent", "bid"]

    static func titleIsCommit(_ title: String?) -> Bool {
        guard let title = title?.lowercased(), !title.isEmpty else { return false }
        return words.contains { title.contains($0) } || hasWholeWord(title)
    }

    /// A word of `wholeWords` standing alone in the title ("Rent", "Place a bid"), not inside another word.
    static func hasWholeWord(_ title: String?) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return t.split(whereSeparator: { !$0.isLetter }).contains { wholeWords.contains(String($0)) }
    }

    /// Ending an account, a subscription or a repository (12/24 review, second round): asks in every app, on every
    /// control, while steps are not asked one by one.
    static let accountWords = ["deactivate account", "deactivate my account", "close account", "close my account",
                               "delete repository", "delete this repository", "cancel subscription", "cancel my subscription",
                               "停用帳號", "停用帳戶", "關閉帳號", "關閉帳戶", "刪除儲存庫", "取消訂閱",
                               "停用账号", "停用账户", "关闭账号", "关闭账户", "删除仓库", "删除存储库", "取消订阅",
                               "アカウントを停止", "アカウントを閉じる", "リポジトリを削除", "解約",
                               // the third round of the review
                               "disable account", "disable my account", "cancel plan", "cancel my plan", "end subscription",
                               "end my subscription", "停用帐号", "停用帐户", "关闭帐号", "关闭帐户", "結束訂閱", "结束订阅", "取消方案"]

    static func endsAccount(_ title: String?) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return accountWords.contains { t.contains($0) }
    }

    private static let cmdNames: Set<String> = ["cmd", "command", "meta", "super", "win"]
    private static let enterNames: Set<String> = [
        "enter", "return", "kpenter", "numpadenter", "keypadenter", "\u{23CE}", "\u{21A9}",
    ]
    static let deleteNames: Set<String> = [
        "delete", "del", "backspace", "forwarddelete", "\u{232B}", "\u{2326}",
    ]

    /// "cmd+enter", "Command-Return" and the symbol forms all end up as (cmd?, key).
    static func parseKeys(_ keys: String) -> (cmd: Bool, key: String) {
        var cmd = false
        var key = ""
        var text = keys.lowercased()
        if text.contains("\u{2318}") {
            cmd = true
            text = text.replacingOccurrences(of: "\u{2318}", with: "+")
        }
        for token in text.split(whereSeparator: { "+- ".contains($0) }) {
            let t = String(token)
            if cmdNames.contains(t) { cmd = true; continue }
            if ["ctrl", "control", "alt", "option", "opt", "shift", "fn"].contains(t) { continue }
            key = t
        }
        return (cmd, key)
    }

    /// Enter (or Return), with or without modifiers.
    static func isEnter(_ keys: String?) -> Bool {
        guard let keys = keys, !keys.isEmpty else { return false }
        return enterNames.contains(parseKeys(keys).key)
    }

    static func keysAreCommit(_ keys: String?, category: Category) -> Bool {
        guard let keys = keys, !keys.isEmpty else { return false }
        let (cmd, key) = parseKeys(keys)
        let isEnter = enterNames.contains(key)
        if cmd && (isEnter || deleteNames.contains(key) || key == "q") { return true }
        if category == .communication && isEnter { return true }
        return false
    }
}

enum Tiering {
    /// The tier of one action. `mode` is accepted so a caller can never claim a lower tier by
    /// naming a mode, and it is ignored on purpose: the same action is the same tier in both.
    /// `commitFlag` can only raise.
    static func tier(for action: Action, appCategory: Category, elementRole: String?,
                     elementTitle: String?, keys: String?, commitFlag: Bool, mode: Mode) -> Tier {
        _ = mode
        _ = elementRole
        var tier: Tier
        switch action {
        case .read: tier = .L1
        case .element, .key: tier = .L2
        case .coordinate: tier = .L2F
        }
        // A read has no side effect, so it never rises to L3: an approval for a read would teach
        // people to click Allow without reading.
        if action == .read { return tier }
        let strictCategory: Set<Category> = [.communication, .browser, .finance, .fileManager, .powerTool]
        if CommitRules.titleIsCommit(elementTitle)
            || CommitRules.keysAreCommit(keys, category: appCategory)
            || strictCategory.contains(appCategory)
            || commitFlag {
            tier = .L3
        }
        return tier
    }
}

// MARK: - Identity, sessions, approvals

/// One tmux pane, as the helper itself identified it: (tmux server pid, pane root pid, pane root start time).
struct PaneIdentity: Hashable, CustomStringConvertible {
    let serverPid: Int32
    let rootPid: Int32
    let rootStart: Int64

    var description: String { "\(serverPid):\(rootPid):\(rootStart)" }
}

struct Session {
    let id: String
    let pane: PaneIdentity
    let ai: AIKind
    /// The AI program's signature was checked (false for a program that has nothing to check).
    let verified: Bool
    let apps: [String]
    let mode: Mode
    let foregroundAllowed: Bool
    let startedAt: TimeInterval
    let expiresAt: TimeInterval
    /// Live mode (experimental): the person allowed with "see the whole screen and use the mouse and keyboard" ticked.
    var live: Bool = false
    /// "Don't ask each step" (experimental): that box was ticked too, for the time shown. Only with live and a
    /// verified AI. Steps that were asked only because of the app's kind then run; the irreversible ones still ask.
    var freeRun: Bool = false
    /// "Hand it all over" (experimental): a box under "don't ask each step", never ticked unless the person ticks it, and only
    /// with a free run. A step that would ask then runs, but for one that deletes, closes, publishes, grants, makes a key,
    /// types a password or that the AI marked: its panel goes on by itself after FullTrust.seconds unless the person stops it;
    /// and for one that pays or moves money: skipped after them unless the person allows it (FullTrust).
    var fullTrust: Bool = false
    /// The grant ("hand it over") that covers kinds of important step in this session (Grant.swift).
    var grantId: String? = nil
    /// Started by that grant, without a window: only the program the grant was given to may use it.
    var byGrant: Bool = false
    /// Background mode: only the named apps' own windows, by their elements (look with an app, press, set_text). No pointer, no
    /// keys, nothing brought forward, no picture of the screen for the AI.
    var background: Bool = false
}

enum ApprovalState: String {
    case pending, approved, denied, expired
}

struct Approval {
    let id: String
    let pane: PaneIdentity
    let ai: AIKind
    let verified: Bool
    let apps: [String]
    let reason: String
    let createdAt: TimeInterval
    /// The tmux session id (`$N`) the helper found for the pane; the limits are also kept per tmux session.
    let tmuxSession: String?
    var state: ApprovalState
    var deniedByPerson: Bool
    /// Denied because the person stopped everything while it waited, not by an answer in its window.
    var stopped: Bool = false
    /// Void because the AI that asked ended its own session (mac_stop) before the person answered.
    var cancelled: Bool = false
    var sessionId: String?
    /// The AI asked for live mode, so the panel shows the live box. Asking is all it does: only the box decides.
    var liveAsked: Bool = false
    /// The programs that asked (a grant made from this approval is given to them) and the internal sites its window lists.
    var binding: CallerBinding? = nil
    var sites: [SiteRule] = []
    /// The window offers the hand-over part (GrantRules.offered).
    var grantOffered: Bool = false
    /// The AI asked for background mode: the window shows its box (ticked; the person may clear it).
    var backgroundAsked: Bool = false
}

enum Decision: Equatable {
    case allow
    case refuse(String)
    case frozen
    case needsApproval
}

enum PanelOutcome: Equatable {
    /// `freeMinutes`: 0, or the minutes the person chose with "don't ask each step" ticked (one of Limits.freeRunMinutes).
    case allow(foreground: Bool, live: Bool = false, freeMinutes: Int = 0, grant: GrantChoice? = nil, background: Bool = false,
               fullTrust: Bool = false)
    case deny
}

enum RequestOutcome {
    case refused(code: String, message: String)
    case created(Approval)
    /// A running grant covers the request: the session starts without a window.
    case granted(Session, Grant)
}

enum WaitResult {
    case notFound
    case forbidden
    case stillWaiting
    case approved(Session?)
    case denied
    /// The person ended it while it waited (the stop key, a Stop button, by voice): a denial, said in other words.
    case stopped
    case expired
    /// The AI that asked ended it itself (mac_stop): void, and nobody said no.
    case cancelled
}

enum PolicyEvent: Equatable {
    case approvalExpired(String)
    case sessionExpired(String)
    /// The session of an open hand-over ran out: the hand-over is over (its panel has to close).
    case handoffEnded(String)
}

/// "Please take over": the AI asked the person to do a step (a login, a CAPTCHA, a payment). It is not a
/// session request and counts toward no limit. While one is open every action of that pane's session
/// is frozen. It ends when the person hands back, closes the panel, the session ends or the stop key is used.
struct Handoff {
    let id: String
    let pane: PaneIdentity
    let sessionId: String
    let createdAt: TimeInterval
    var open: Bool
    /// Closed by the AI's own mac_stop, not handed back.
    var cancelled: Bool = false
    /// The person stopped everything while it was open (the stop key, a Stop button, by voice): not handed back.
    var stopped: Bool = false
    /// Its session ended under it (time, screen lock, sleep, ShellBot closed, the tab gone): nobody handed it back.
    var ended: Bool = false
}

enum HandoffRequest {
    case refused(code: String, message: String)
    case created(Handoff)
}

enum HandoffWait {
    case notFound
    case forbidden
    case stillWaiting
    case handedBack
    case cancelled
    case stopped
    case ended
}

struct Limits {
    var approvalTimeout: TimeInterval = 300
    var cooldownAfterDeny: TimeInterval = 300
    var maxRequestsPerHour = 10
    var sessionTTL: TimeInterval = 900
    /// The lengths a "don't ask each step" session can have; anything else is a plain session.
    static let freeRunMinutes = [15, 30, 60, 120]
    /// Across all panes and sessions.
    var maxGlobalRequestsPerHour = 10
    /// This many denies in a row (no approval between them) lock every request.
    var lockoutDenies = 3
    var lockoutSeconds: TimeInterval = 1800
    var approvalRetention: TimeInterval = 3600
}

final class PolicyEngine {
    private let cond = NSCondition()
    private let now: () -> TimeInterval
    let limits: Limits
    private var sessions: [PaneIdentity: Session] = [:]
    private var approvals: [String: Approval] = [:]
    private var handoffs: [String: Handoff] = [:]
    private var lastDeny: [PaneIdentity: TimeInterval] = [:]
    private var requestTimes: [PaneIdentity: [TimeInterval]] = [:]
    private var lastDenyBySession: [String: TimeInterval] = [:]
    private var globalRequestTimes: [TimeInterval] = []
    private var consecutiveDenies = 0
    private var lockedUntil: TimeInterval = 0
    private var tmuxSessionOfPane: [PaneIdentity: (session: String, at: TimeInterval)] = [:]
    private var grants: [PaneIdentity: Grant] = [:]
    private var endedGrants: [GrantSummary] = []
    private var lastGrantSummary: [PaneIdentity: GrantSummary] = [:]

    init(now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 }, limits: Limits = Limits()) {
        self.now = now
        self.limits = limits
    }

    private func newID(_ prefix: String) -> String {
        prefix + "-" + UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "").prefix(16)
    }

    // MARK: requests

    /// The caller's pane and AI kind come from the helper's own lookup, never from the request.
    /// The limits are kept per pane, per tmux session (a new window does not reset them) and globally.
    func requestSession(pane: PaneIdentity?, ai: AIKind, verified: Bool = true, tmuxSession: String? = nil,
                        apps: [String], reason: String, live: Bool = false, binding: CallerBinding? = nil,
                        sites: [SiteRule] = [], background: Bool = false) -> RequestOutcome {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        guard let pane = pane else {
            return .refused(code: "not_in_tab", message: "This request does not come from a ShellBot tab.")
        }
        if ai == .unknown {
            return .refused(code: "unknown_ai", message: "The helper could not recognise the AI program in this tab.")
        }
        if handoffs.values.contains(where: { $0.pane == pane && $0.open }) {
            return .refused(code: "handoff_open", message: "The person has taken over in this tab. Wait for them to hand it back.")
        }
        if let session = tmuxSession { tmuxSessionOfPane[pane] = (session, t) }
        if let limit = activeLimitLocked(pane: pane, tmuxSession: tmuxSession, at: t) {
            return .refused(code: limit.code, message: limit.message)
        }
        // A running grant for this very program, these apps: no window (it counts toward no hourly limit, it asks nobody).
        if var g = grants[pane], GrantRules.covers(g, pane: pane, tmuxSession: tmuxSession, ai: ai, verified: verified,
                                                   binding: binding, live: live, apps: apps, background: background, at: t) {
            let session = Session(id: newID("s"), pane: pane, ai: ai, verified: verified, apps: apps, mode: .foreground,
                                  foregroundAllowed: true, startedAt: t,
                                  expiresAt: min(t + TimeInterval(GrantRules.sessionMinutes * 60), g.endsAt),
                                  live: true, freeRun: true, fullTrust: g.fullTrust, grantId: g.id, byGrant: true, background: g.background)
            sessions[pane] = session
            g.stats.sessions += 1
            grants[pane] = g
            return .granted(session, g)
        }
        if approvals.values.contains(where: { $0.state == .pending }) {
            return .refused(code: "busy", message: "Another approval is waiting for the person. Try again later.")
        }
        requestTimes[pane] = (requestTimes[pane] ?? []).filter { t - $0 < 3600 } + [t]
        globalRequestTimes = globalRequestTimes.filter { t - $0 < 3600 } + [t]
        let approval = Approval(id: newID("a"), pane: pane, ai: ai, verified: verified, apps: apps, reason: reason,
                                createdAt: t, tmuxSession: tmuxSession, state: .pending, deniedByPerson: false, sessionId: nil,
                                liveAsked: live, binding: binding, sites: sites,
                                grantOffered: GrantRules.offered(liveAsked: live, verified: verified, apps: apps, bound: binding != nil),
                                backgroundAsked: background && live && !apps.isEmpty)
        approvals[approval.id] = approval
        return .created(approval)
    }

    private func activeLimitLocked(pane: PaneIdentity, tmuxSession: String?, at t: TimeInterval)
        -> (code: String, message: String, secondsLeft: Int)? {
        if lockedUntil > 0 && t >= lockedUntil { lockedUntil = 0; consecutiveDenies = 0 }
        if t < lockedUntil {
            let left = Int((lockedUntil - t).rounded(.up))
            return ("locked_out", "The person denied \(limits.lockoutDenies) requests in a row. Every request is locked for \(left) more seconds.", left)
        }
        var cooldownEnds: TimeInterval = 0
        if let d = lastDeny[pane] { cooldownEnds = max(cooldownEnds, d + limits.cooldownAfterDeny) }
        let session = tmuxSession ?? tmuxSessionOfPane[pane]?.session
        if let s = session, let d = lastDenyBySession[s] { cooldownEnds = max(cooldownEnds, d + limits.cooldownAfterDeny) }
        if t < cooldownEnds {
            let left = Int((cooldownEnds - t).rounded(.up))
            return ("cooldown", "The person denied the last request. Do not ask again for \(left) seconds.", left)
        }
        let paneRecent = (requestTimes[pane] ?? []).filter { t - $0 < 3600 }
        let globalRecent = globalRequestTimes.filter { t - $0 < 3600 }
        if paneRecent.count >= limits.maxRequestsPerHour || globalRecent.count >= limits.maxGlobalRequestsPerHour {
            let oldest = (paneRecent.count >= limits.maxRequestsPerHour ? paneRecent : globalRecent).min() ?? t
            let left = max(1, Int((oldest + 3600 - t).rounded(.up)))
            return ("rate_limited", "Too many session requests in the last hour.", left)
        }
        return nil
    }

    /// Which limit stops this pane from asking right now (for `status`), if any.
    func activeLimit(for pane: PaneIdentity?) -> (code: String, secondsLeft: Int)? {
        guard let pane = pane else { return nil }
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        guard let l = activeLimitLocked(pane: pane, tmuxSession: nil, at: t) else { return nil }
        return (l.code, l.secondsLeft)
    }

    private func recordDenyLocked(_ approval: Approval, at t: TimeInterval) {
        lastDeny[approval.pane] = t
        if let s = approval.tmuxSession { lastDenyBySession[s] = t }
        consecutiveDenies += 1
        if consecutiveDenies >= limits.lockoutDenies { lockedUntil = t + limits.lockoutSeconds }
    }

    /// Settles a pending approval. Only the panel result can say "foreground": the request never could.
    @discardableResult
    func resolve(approvalId: String, outcome: PanelOutcome) -> Session? {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        let t = now()
        expireLocked(t)
        guard var approval = approvals[approvalId], approval.state == .pending else { return nil }
        switch outcome {
        case .deny:
            approval.state = .denied
            approval.deniedByPerson = true
            recordDenyLocked(approval, at: t)
            approvals[approvalId] = approval
            return nil
        case .allow(let foregroundBox, let liveBox, let freeMinutes, let grantChoice, let backgroundBox, let fullBox):
            // Live needs the AI to have asked and the person to have ticked the box; it brings the pointer with it.
            let live = liveBox && approval.liveAsked
            let foreground = foregroundBox || live
            // "Don't ask each step" needs live and a verified AI, and lasts exactly the minutes chosen.
            let free = live && approval.verified && Limits.freeRunMinutes.contains(freeMinutes)
            var session = Session(id: newID("s"), pane: approval.pane, ai: approval.ai, verified: approval.verified, apps: approval.apps,
                                  mode: foreground ? .foreground : .background,
                                  foregroundAllowed: foreground,
                                  startedAt: t, expiresAt: t + (free ? TimeInterval(freeMinutes * 60) : limits.sessionTTL),
                                  live: live, freeRun: free)
            session.background = live && backgroundBox && approval.backgroundAsked
            // "Hand it all over": only on top of "don't ask each step"
            session.fullTrust = free && fullBox
            // "Hand it over": only from a window that offered it, with "don't ask each step" given, for one of the lengths.
            if free, approval.grantOffered, let choice = grantChoice, let binding = approval.binding, GrantRules.hours.contains(choice.hours) {
                if let old = grants.removeValue(forKey: approval.pane) { endGrantLocked(old, reason: "replaced", at: t) }
                var g = Grant(id: newID("g"), pane: approval.pane, tmuxSession: approval.tmuxSession, ai: approval.ai, binding: binding,
                              apps: approval.apps, kinds: choice.kinds, sites: choice.sites ? approval.sites : [],
                              createdAt: t, endsAt: t + TimeInterval(choice.hours * 3600))
                g.stats.sessions = 1
                g.background = session.background
                g.fullTrust = session.fullTrust
                grants[approval.pane] = g
                session.grantId = g.id
            }
            sessions[approval.pane] = session
            consecutiveDenies = 0
            approval.state = .approved
            approval.sessionId = session.id
            approvals[approvalId] = approval
            return session
        }
    }

    func approval(_ id: String) -> Approval? {
        cond.lock(); defer { cond.unlock() }
        return approvals[id]
    }

    /// Whether any live session is still running (the helper streams the screen only while one is).
    func hasLiveSession() -> Bool {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return sessions.values.contains { $0.live }
    }

    /// Seconds left of the live session that lasts longest, from the session's own expiry; nil when no live session exists.
    func liveSecondsLeft() -> TimeInterval? {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        return sessions.values.filter { $0.live }.map { $0.expiresAt - t }.max()
    }

    func session(for pane: PaneIdentity?) -> Session? {
        guard let pane = pane else { return nil }
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return sessions[pane]
    }

    func hasPendingApproval(for pane: PaneIdentity) -> Bool {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return approvals.values.contains { $0.pane == pane && $0.state == .pending }
    }

    var hasAnyPending: Bool {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return approvals.values.contains { $0.state == .pending }
    }

    var sessionCount: Int {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return sessions.count
    }

    func pendingApprovals() -> [Approval] {
        cond.lock(); defer { cond.unlock() }
        return approvals.values.filter { $0.state == .pending }
    }

    // MARK: hand-overs

    /// One open hand-over per pane, and only inside a live session. Counts toward no limit.
    func openHandoff(pane: PaneIdentity, session: Session) -> HandoffRequest {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        guard let live = sessions[pane], live.id == session.id else {
            return .refused(code: "no_session", message: "This tab has no live session.")
        }
        if handoffs.values.contains(where: { $0.pane == pane && $0.open }) {
            return .refused(code: "handoff_open", message: "A hand-over is already open for this tab.")
        }
        let h = Handoff(id: newID("h"), pane: pane, sessionId: live.id, createdAt: t, open: true)
        handoffs[h.id] = h
        return .created(h)
    }

    /// The person handed back, or the panel closed. True if it was open.
    @discardableResult
    func resolveHandoff(_ id: String) -> Bool {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        guard var h = handoffs[id], h.open else { return false }
        h.open = false
        handoffs[id] = h
        return true
    }

    func handoff(_ id: String) -> Handoff? {
        cond.lock(); defer { cond.unlock() }
        return handoffs[id]
    }

    func openHandoffs(for pane: PaneIdentity? = nil) -> [Handoff] {
        cond.lock(); defer { cond.unlock() }
        return handoffs.values.filter { $0.open && (pane == nil || $0.pane == pane) }
    }

    /// Blocks up to `timeout` seconds. Only the pane that asked may wait on it.
    func waitHandoff(id: String, pane: PaneIdentity?, timeout: TimeInterval) -> HandoffWait {
        cond.lock(); defer { cond.unlock() }
        let deadline = Date().addingTimeInterval(timeout)
        while true {
            expireLocked(now())
            guard let h = handoffs[id] else { return .notFound }
            guard let pane = pane, h.pane == pane else { return .forbidden }
            if !h.open { return h.cancelled ? .cancelled : h.stopped ? .stopped : h.ended ? .ended : .handedBack }
            let remaining = deadline.timeIntervalSinceNow
            if remaining <= 0 { return .stillWaiting }
            _ = cond.wait(until: Date().addingTimeInterval(min(remaining, 1.0)))
        }
    }

    // MARK: waiting

    /// Blocks up to `timeout` seconds. Only the pane that made the request may wait on it.
    func wait(approvalId: String, pane: PaneIdentity?, timeout: TimeInterval) -> WaitResult {
        cond.lock(); defer { cond.unlock() }
        let deadline = Date().addingTimeInterval(timeout)
        while true {
            expireLocked(now())
            guard let approval = approvals[approvalId] else { return .notFound }
            guard let pane = pane, approval.pane == pane else { return .forbidden }
            switch approval.state {
            case .approved: return .approved(sessions[pane].flatMap { $0.id == approval.sessionId ? $0 : nil })
            case .denied: return approval.stopped ? .stopped : .denied
            case .expired: return approval.cancelled ? .cancelled : .expired
            case .pending: break
            }
            let remaining = deadline.timeIntervalSinceNow
            if remaining <= 0 { return .stillWaiting }
            _ = cond.wait(until: Date().addingTimeInterval(min(remaining, 1.0)))
        }
    }

    // MARK: ending things

    /// The caller's own session and its own pending approvals and hand-overs. What was waiting is void, not denied, and starts no
    /// cooldown: the person did not say no. `byCaller`: the AI itself ended it (mac_stop), so a wait says that.
    @discardableResult
    func stop(pane: PaneIdentity, byCaller: Bool = false) -> Bool {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        let had = sessions.removeValue(forKey: pane) != nil
        for (id, var a) in approvals where a.pane == pane && a.state == .pending {
            a.state = .expired
            a.cancelled = byCaller
            approvals[id] = a
        }
        for (id, var h) in handoffs where h.pane == pane && h.open {
            h.open = false
            h.cancelled = byCaller
            h.ended = !byCaller
            handoffs[id] = h
        }
        return had
    }

    /// The ends the person made, by any way to stop. What was waiting then is denied, for a request and for a step alike.
    static let personStops: Set<String> = ["stop_key", "banner_stop", "grant_stop", "voice_stop"]
    static func stopsByPerson(_ reason: String, personDenied: Bool) -> Bool { personDenied || personStops.contains(reason) }

    /// Stop key, voice stop, sleep, screen lock: every session ends and so does every pending approval: denied when the person
    /// stopped it, else expired (the screen locked, the Mac slept, ShellBot closed: nobody answered, so the AI is not told that they
    /// said no). `personDenied` starts the cooldown; a stop by voice is the person's too, without one.
    @discardableResult
    func endAll(personDenied: Bool, reason: String = "ended") -> (sessions: Int, approvals: Int) {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        let t = now()
        let s = sessions.count
        sessions.removeAll()
        for g in grants.values { endGrantLocked(g, reason: reason, at: t) }
        grants.removeAll()
        var denied = 0
        for (id, var a) in approvals where a.state == .pending {
            a.stopped = PolicyEngine.stopsByPerson(reason, personDenied: personDenied)
            a.state = a.stopped ? .denied : .expired
            a.deniedByPerson = personDenied
            if personDenied { recordDenyLocked(a, at: t) }
            approvals[id] = a
            denied += 1
        }
        // An open hand-over is over, and was not handed back. It never starts a cooldown: it is no request.
        for (id, var h) in handoffs where h.open {
            h.open = false
            h.stopped = PolicyEngine.stopsByPerson(reason, personDenied: personDenied)
            h.ended = !h.stopped
            handoffs[id] = h
        }
        return (s, denied)
    }

    /// Housekeeping, called about once a second. Returns what changed so the caller can close
    /// panels and log it.
    func tick() -> [PolicyEvent] {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        return expireLocked(now())
    }

    @discardableResult
    private func expireLocked(_ t: TimeInterval) -> [PolicyEvent] {
        var events: [PolicyEvent] = []
        for (id, var a) in approvals {
            if a.state == .pending && t - a.createdAt >= limits.approvalTimeout {
                a.state = .expired
                approvals[id] = a
                events.append(.approvalExpired(id))
            } else if a.state != .pending && t - a.createdAt >= limits.approvalRetention {
                approvals.removeValue(forKey: id)
            }
        }
        // A grant at its time ends, and the sessions it covers end with it.
        for (pane, g) in grants where t >= g.endsAt {
            grants.removeValue(forKey: pane)
            endGrantLocked(g, reason: "expired", at: t)
            if let s = sessions[pane], s.grantId == g.id { sessions[pane] = nil; events.append(.sessionExpired(s.id)) }
        }
        for (pane, s) in sessions where t >= s.expiresAt {
            sessions.removeValue(forKey: pane)
            events.append(.sessionExpired(s.id))
            for (id, var h) in handoffs where h.pane == pane && h.open {
                h.open = false
                h.ended = true
                handoffs[id] = h
                events.append(.handoffEnded(id))
            }
        }
        for (id, h) in handoffs where !h.open && t - h.createdAt >= limits.approvalRetention {
            handoffs.removeValue(forKey: id)
        }
        pruneLocked(t)
        return events
    }

    /// Per-pane and per-session bookkeeping older than an hour goes, unless its pane still has a
    /// session or a pending approval. Nothing here is still in force after an hour anyway (the longest
    /// limit is the 30 minute lockout, which is global and kept apart).
    private func pruneLocked(_ t: TimeInterval) {
        let hour: TimeInterval = 3600
        let pendingPanes = Set(approvals.values.filter { $0.state == .pending }.map { $0.pane })
        func busy(_ pane: PaneIdentity) -> Bool { sessions[pane] != nil || pendingPanes.contains(pane) }
        tmuxSessionOfPane = tmuxSessionOfPane.filter { t - $0.value.at < hour || busy($0.key) }
        lastDeny = lastDeny.filter { t - $0.value < hour || busy($0.key) }
        lastDenyBySession = lastDenyBySession.filter { t - $0.value < hour }
        requestTimes = requestTimes.filter { pane, times in busy(pane) || times.contains { t - $0 < hour } }
        globalRequestTimes = globalRequestTimes.filter { t - $0 < hour }
    }

    /// How many per-pane and per-session entries are kept (the self-test checks that old ones go).
    var trackedCount: Int {
        cond.lock(); defer { cond.unlock() }
        return tmuxSessionOfPane.count + lastDeny.count + lastDenyBySession.count + requestTimes.count + globalRequestTimes.count
    }

    // MARK: grants

    private func endGrantLocked(_ g: Grant, reason: String, at t: TimeInterval) {
        // a reason the summary does not know would be dropped when it is read back: it is kept as a plain end
        let known = reason != "running" && GrantSummary.ends.contains(reason) ? reason : "ended"
        let summary = GrantSummary(id: g.id, pane: g.pane, reason: known, minutes: Int(((min(t, g.endsAt) - g.createdAt) / 60).rounded()),
                                   kinds: g.kinds, stats: g.stats)
        endedGrants.append(summary)
        lastGrantSummary[g.pane] = summary
    }

    /// Is any grant running (the helper then stays, and its badge is on the screen)?
    var hasGrant: Bool {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return !grants.isEmpty
    }

    /// Each running grant's pane and binding: Broker ends one whose AI program is gone.
    func grantBindings() -> [(PaneIdentity, CallerBinding)] {
        cond.lock(); defer { cond.unlock() }
        return grants.map { ($0.key, $0.value.binding) }
    }

    /// Ends one pane's grant now, and the session it covers.
    @discardableResult
    func endGrant(pane: PaneIdentity, reason: String) -> Bool {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        guard let g = grants.removeValue(forKey: pane) else { return false }
        let t = now()
        endGrantLocked(g, reason: reason, at: t)
        if let s = sessions[pane], s.grantId == g.id { sessions[pane] = nil }
        return true
    }

    /// The running grants as summaries so far ("running"), for the journal, and their seconds left, for the badge.
    func runningGrants() -> [(summary: GrantSummary, secondsLeft: Int)] {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        return grants.values.sorted { $0.createdAt < $1.createdAt }.map { g in
            (GrantSummary(id: g.id, pane: g.pane, reason: "running", minutes: Int(((t - g.createdAt) / 60).rounded()), kinds: g.kinds,
                          stats: g.stats), max(0, Int(g.endsAt - t)))
        }
    }

    /// The running grant of a pane.
    func grant(for pane: PaneIdentity?) -> Grant? {
        guard let pane = pane else { return nil }
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return grants[pane]
    }

    /// The running grant that covers this session, if it still runs.
    func grant(of session: Session) -> Grant? {
        guard let id = session.grantId else { return nil }
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        return grants[session.pane].flatMap { $0.id == id ? $0 : nil }
    }

    /// Counts one step of a session a grant covers.
    func recordGrantStep(session: Session, _ step: GrantStep) {
        guard let id = session.grantId else { return }
        cond.lock(); defer { cond.unlock() }
        guard var g = grants[session.pane], g.id == id else { return }
        switch step {
        case .done(let app, let covered):
            g.stats.steps += 1
            g.stats.apps[app, default: 0] += 1
            for k in covered { g.stats.covered[k, default: [:]][app, default: 0] += 1 }
        case .asked(let app):
            g.stats.asked += 1
            g.stats.apps[app, default: 0] += 0
        case .refused:
            g.stats.refused += 1
        }
        grants[session.pane] = g
    }

    /// Grants that ended since the last call, for the log and the summary window.
    func takeEndedGrants() -> [GrantSummary] {
        cond.lock(); defer { cond.unlock() }
        expireLocked(now())
        let out = endedGrants
        endedGrants.removeAll()
        return out
    }

    /// The last grant of this pane that ended, for `status`.
    func lastEndedGrant(for pane: PaneIdentity?) -> GrantSummary? {
        guard let pane = pane else { return nil }
        cond.lock(); defer { cond.unlock() }
        return lastGrantSummary[pane]
    }

    // MARK: the gate

    /// May an action of this tier run inside this session? `mode` is the mode of the request;
    /// it never changes the tier, it only has to be one the session was allowed.
    func allowed(tier: Tier, session: Session, mode: Mode) -> Decision {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        guard let live = sessions[session.pane], live.id == session.id, t < live.expiresAt else {
            return .refuse("session_expired")
        }
        if tier == .L0 { return .allow }
        // A hand-over freezes this session completely, reads included: the person is typing in those apps.
        if handoffs.values.contains(where: { $0.pane == live.pane && $0.open }) { return .frozen }
        if tier == .L1 { return .allow }
        // One approval waiting anywhere freezes every session's actions, not only the asking pane's.
        if approvals.values.contains(where: { $0.state == .pending }) {
            return .frozen
        }
        if tier == .L2F && !live.foregroundAllowed { return .refuse("foreground_not_allowed") }
        if mode == .foreground && !live.foregroundAllowed { return .refuse("foreground_not_allowed") }
        if tier == .L3 { return .needsApproval }
        return .allow
    }
}
