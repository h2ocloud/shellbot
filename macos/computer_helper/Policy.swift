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
    ]

    static func titleIsCommit(_ title: String?) -> Bool {
        guard let title = title?.lowercased(), !title.isEmpty else { return false }
        return words.contains { title.contains($0) }
    }

    private static let cmdNames: Set<String> = ["cmd", "command", "meta", "super", "win"]
    private static let enterNames: Set<String> = [
        "enter", "return", "kpenter", "numpadenter", "keypadenter", "\u{23CE}", "\u{21A9}",
    ]
    private static let deleteNames: Set<String> = [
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
        let strictCategory: Set<Category> = [.communication, .browser, .finance, .fileManager]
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
    var state: ApprovalState
    var deniedByPerson: Bool
    var sessionId: String?
}

enum Decision: Equatable {
    case allow
    case refuse(String)
    case frozen
    case needsApproval
}

enum PanelOutcome: Equatable {
    case allow(foreground: Bool)
    case deny
}

enum RequestOutcome {
    case refused(code: String, message: String)
    case created(Approval)
}

enum WaitResult {
    case notFound
    case forbidden
    case stillWaiting
    case approved(Session?)
    case denied
    case expired
}

enum PolicyEvent: Equatable {
    case approvalExpired(String)
    case sessionExpired(String)
}

struct Limits {
    var approvalTimeout: TimeInterval = 300
    var cooldownAfterDeny: TimeInterval = 300
    var maxRequestsPerHour = 10
    var sessionTTL: TimeInterval = 900
    var approvalRetention: TimeInterval = 3600
}

final class PolicyEngine {
    private let cond = NSCondition()
    private let now: () -> TimeInterval
    let limits: Limits
    private var sessions: [PaneIdentity: Session] = [:]
    private var approvals: [String: Approval] = [:]
    private var lastDeny: [PaneIdentity: TimeInterval] = [:]
    private var requestTimes: [PaneIdentity: [TimeInterval]] = [:]

    init(now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 }, limits: Limits = Limits()) {
        self.now = now
        self.limits = limits
    }

    private func newID(_ prefix: String) -> String {
        prefix + "-" + UUID().uuidString.lowercased().replacingOccurrences(of: "-", with: "").prefix(16)
    }

    // MARK: requests

    /// The caller's pane and AI kind come from the helper's own lookup, never from the request.
    func requestSession(pane: PaneIdentity?, ai: AIKind, verified: Bool = true, apps: [String], reason: String) -> RequestOutcome {
        cond.lock(); defer { cond.unlock() }
        let t = now()
        expireLocked(t)
        guard let pane = pane else {
            return .refused(code: "not_in_tab", message: "This request does not come from a ShellBot tab.")
        }
        if ai == .unknown {
            return .refused(code: "unknown_ai", message: "The helper could not recognise the AI program in this tab.")
        }
        if let denied = lastDeny[pane], t - denied < limits.cooldownAfterDeny {
            let left = Int((limits.cooldownAfterDeny - (t - denied)).rounded(.up))
            return .refused(code: "cooldown", message: "The person denied the last request. Do not ask again for \(left) seconds.")
        }
        let recent = (requestTimes[pane] ?? []).filter { t - $0 < 3600 }
        requestTimes[pane] = recent
        if recent.count >= limits.maxRequestsPerHour {
            return .refused(code: "rate_limited", message: "Too many requests from this tab in the last hour.")
        }
        if approvals.values.contains(where: { $0.state == .pending }) {
            return .refused(code: "busy", message: "Another approval is waiting for the person. Try again later.")
        }
        requestTimes[pane] = recent + [t]
        let approval = Approval(id: newID("a"), pane: pane, ai: ai, verified: verified, apps: apps, reason: reason,
                                createdAt: t, state: .pending, deniedByPerson: false, sessionId: nil)
        approvals[approval.id] = approval
        return .created(approval)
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
            lastDeny[approval.pane] = t
            approvals[approvalId] = approval
            return nil
        case .allow(let foreground):
            let session = Session(id: newID("s"), pane: approval.pane, ai: approval.ai, verified: approval.verified, apps: approval.apps,
                                  mode: foreground ? .foreground : .background,
                                  foregroundAllowed: foreground,
                                  startedAt: t, expiresAt: t + limits.sessionTTL)
            sessions[approval.pane] = session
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
            case .denied: return .denied
            case .expired: return .expired
            case .pending: break
            }
            let remaining = deadline.timeIntervalSinceNow
            if remaining <= 0 { return .stillWaiting }
            _ = cond.wait(until: Date().addingTimeInterval(min(remaining, 1.0)))
        }
    }

    // MARK: ending things

    /// The caller's own session and its own pending approvals. A cancelled approval is a denial
    /// that does not start the cooldown: the person did not say no.
    @discardableResult
    func stop(pane: PaneIdentity) -> Bool {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        let had = sessions.removeValue(forKey: pane) != nil
        for (id, var a) in approvals where a.pane == pane && a.state == .pending {
            a.state = .denied
            approvals[id] = a
        }
        return had
    }

    /// Stop key, sleep, screen lock: every session ends and every pending approval is denied.
    @discardableResult
    func endAll(personDenied: Bool) -> (sessions: Int, approvals: Int) {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        let t = now()
        let s = sessions.count
        sessions.removeAll()
        var denied = 0
        for (id, var a) in approvals where a.state == .pending {
            a.state = .denied
            a.deniedByPerson = personDenied
            if personDenied { lastDeny[a.pane] = t }
            approvals[id] = a
            denied += 1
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
        for (pane, s) in sessions where t >= s.expiresAt {
            sessions.removeValue(forKey: pane)
            events.append(.sessionExpired(s.id))
        }
        return events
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
        if tier == .L0 || tier == .L1 { return .allow }
        if approvals.values.contains(where: { $0.pane == live.pane && $0.state == .pending }) {
            return .frozen
        }
        if tier == .L2F && !live.foregroundAllowed { return .refuse("foreground_not_allowed") }
        if mode == .foreground && !live.foregroundAllowed { return .refuse("foreground_not_allowed") }
        if tier == .L3 { return .needsApproval }
        return .allow
    }
}
