import Foundation

struct Reply {
    var id: Any?
    var ok: Bool
    var status: String
    var result: [String: Any]?
    var error: String?
    /// Not sent to the caller: what the audit log says instead of the status, and the tmux image it saw.
    var logNote: String?
    var tmux: String?
    /// Not sent either: the app and control a live step acted on, for the audit log.
    var target: AuditTarget?

    static func fail(_ id: Any?, _ status: String, _ message: String) -> Reply {
        Reply(id: id, ok: false, status: status, result: nil, error: message)
    }

    func data() -> Data {
        var obj: [String: Any] = ["id": id ?? NSNull(), "ok": ok, "status": status]
        if let result = result { obj["result"] = result }
        if let error = error { obj["error"] = error }
        let body = (try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys, .withoutEscapingSlashes]))
            ?? Data("{\"ok\":false,\"status\":\"internal_error\"}".utf8)
        return body + Data("\n".utf8)
    }
}

/// Turns one request line plus the helper's own identification of the caller into a reply.
/// The tier of every tool is fixed here; nothing the caller writes can change it.
typealias Out = (Reply, Tier?, String?, String?, [String])

final class Broker {
    static let version = "0.1.0"
    static let bundleIDPattern = "^[A-Za-z0-9._-]{1,255}$"
    static let maxApps = 20
    static let tmuxChangedMessage = "tmux was updated or replaced and ShellBot has not been restarted since; "
        + "restart ShellBot (or quit and reopen it) and try again."
    static let knownTools: Set<String> = ["status", "session_request", "wait", "apps", "stop", "ask_human", "permissions", "voice",
                                          "look", "watch", "click", "drag", "scroll", "type", "key", "press", "set_text", "open"]
    static let liveTools: Set<String> = ["look", "watch", "click", "drag", "scroll", "type", "key", "press", "set_text", "open"]
    static let reasonLimit = 300

    let policy: PolicyEngine
    let services: Services
    let log: AuditLog?
    let tabs: TabVerifier
    /// The tmux image the person last approved. Same account can write the file: a visible prompt and an audit trail, not a boundary.
    let trust: TmuxTrustStore?
    private let pendingLock = NSLock()
    private var pendingTmux: [String: String] = [:]
    let now: () -> TimeInterval
    /// Live mode's machine side (experimental). nil: the live tools answer not_available.
    var live: LiveBackend?
    /// Per-pane looks and the pending live steps.
    let liveState = LiveState()
    /// The `permissions` tool's "relaunch": the real helper exits here; a test only counts.
    var onRelaunch: (() -> Void)?
    /// How long `wait` blocks. 30 s in the product; a test can shorten it.
    var waitLimit: TimeInterval = 30
    /// How long mac_open waits for the app to be the front app before it answers front: false.
    var openFrontWait: TimeInterval = 2
    /// Why sessions last ended (stop_key, banner_stop, screen_locked, the sleep notices, expired, stopped, voice_stop, shellbot_gone)
    /// and a counter that goes up at every end: ShellBot's voice mode reads it (the `voice` tool) to turn the microphone
    /// off when the person used the stop key, locked the screen or the session ran out.
    private let endLock = NSLock()
    private var lastEnd = ("", 0)

    /// Every end (all of them, a session that ran out, one tab's stop) also drops the "view switched by voice" note, so a later session
    /// never starts with it.
    func noteEnd(_ reason: String) {
        endLock.lock(); lastEnd = (reason, lastEnd.1 + 1); switchedTab = nil; endLock.unlock()
    }

    /// The tab ShellBot switched to by voice ("view switched by voice", the `voice` tool's `switched`), kept under the same lock.
    /// While it is set, a refused step on ShellBot's own app says so (`blockedAppMessage`); every end of sessions clears it.
    private var switchedTab: String?

    func voiceSwitchedTab() -> String? {
        endLock.lock(); defer { endLock.unlock() }
        return switchedTab
    }

    private func setVoiceSwitched(_ tab: String?) {
        endLock.lock(); switchedTab = tab; endLock.unlock()
    }

    /// A tab's name as the refusal shows it: control characters gone, whitespace collapsed, 40 characters at most.
    static func cleanTabName(_ raw: String) -> String {
        let kept = String(String.UnicodeScalarView(raw.unicodeScalars.filter {
            $0.properties.generalCategory != .format && ($0.properties.generalCategory != .control || " \t\n\r".unicodeScalars.contains($0))
        }))
        let words = kept.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        return String(words.prefix(40)).trimmingCharacters(in: .whitespaces)
    }

    static let switchedSidPattern = "^[A-Za-z0-9_-]{1,40}$"

    /// The checked arguments of `voice` / `switched` with "on": nil when any is wrong. The sid is matched to a pattern and the score
    /// is a number, so the audit line may carry both; the tab's name is only ever shown to the AI, never written down.
    static func switchedArgs(_ args: [String: Any]) -> (sid: String, tab: String, score: Double)? {
        guard let sid = args["sid"] as? String, sid.range(of: switchedSidPattern, options: .regularExpression) != nil,
              let tabRaw = args["tab"] as? String,
              let n = args["score"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
              n.doubleValue >= 0, n.doubleValue <= 1 else { return nil }
        let tab = cleanTabName(tabRaw)
        return tab.isEmpty ? nil : (sid, tab, n.doubleValue)
    }

    init(policy: PolicyEngine, services: Services, log: AuditLog?, tabs: TabVerifier, trust: TmuxTrustStore? = nil,
         now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 }) {
        self.trust = trust
        self.policy = policy
        self.services = services
        self.log = log
        self.tabs = tabs
        self.now = now
    }

    /// Something is going on: the helper does not exit when idle. A running grant (it may last hours with the AI quiet) and a
    /// summary on the screen (it stays until the person closes it) count.
    var isBusy: Bool {
        policy.sessionCount > 0 || policy.hasAnyPending || liveState.hasPending() || policy.hasGrant || services.summariesOpen > 0
    }

    /// GrantJournal's two files (nil: none, as in most self-tests).
    var journalRunning: String?
    var journalSummaries: String?
    /// Is this process (pid, start time) still running? A grant whose AI program has ended ends too (nil: not checked).
    var processAlive: ((Int32, Int64) -> Bool)?
    private var journalData = Data()
    private var badgeText: String?

    // MARK: entry point

    func handle(line: Data, caller: CallerInfo) -> Reply {
        guard let obj = (try? JSONSerialization.jsonObject(with: line)) as? [String: Any] else {
            let r = Reply.fail(nil, "bad_request", "The request is not a JSON object.")
            log?.record(caller: caller, tool: "?", tier: nil, decision: "refused:bad_request", session: nil, approval: nil, apps: [])
            return r
        }
        let id = obj["id"]
        guard let tool = obj["tool"] as? String else {
            let r = Reply.fail(id, "bad_request", "The request has no \"tool\".")
            log?.record(caller: caller, tool: "?", tier: nil, decision: "refused:bad_request", session: nil, approval: nil, apps: [])
            return r
        }
        let args = obj["args"] as? [String: Any] ?? [:]
        // The two visual-effect switches ShellBot's settings page keeps (Fx.swift). They only change how the pointer and the
        // screen are drawn: no tool reads them, so they decide, start, extend and approve nothing. Not an audit line.
        if let fx = obj["fx"] as? [String: Any] {
            let f = FxRules.flags(from: fx)
            live?.setFx(cursor: f.cursor, screen: f.screen)
        }
        // A "mode" in args is never read: the mode of a session is decided by the person, in the panel.
        // Only the known tool names reach the log; anything else is one fixed token, so no free
        // text from the caller is ever written down.
        let logTool = Broker.knownTools.contains(tool) ? tool : "unknown_tool"
        let out: Out
        switch tool {
        case "status": out = (status(id, caller), .L0, nil, nil, [])
        case "session_request": out = sessionRequest(id, caller, args)
        case "wait": out = wait(id, caller, args)
        case "apps": out = appsTool(id, caller)
        case "stop": out = stop(id, caller)
        case "ask_human": out = askHuman(id, caller, args)
        // The settings page's two buttons run in ShellBot itself, which is not in a tab. A program in a tab (an AI) is
        // refused: it can neither make macOS ask the person nor restart the helper.
        case "permissions": out = caller.kind == .notInTab ? permissionsTool(id, args)
            : (Reply.fail(id, "not_from_a_tab", "Permissions are asked from ShellBot's settings, not from a tab."), .L0, nil, nil, [])
        // ShellBot's voice mode, which runs in ShellBot itself (not in a tab): end every session (like the stop key) or
        // read how many there are and why they last ended. It can neither start nor lengthen a session; an AI in a tab
        // is refused.
        case "voice": out = caller.kind == .notInTab ? voiceTool(id, args)
            : (Reply.fail(id, "not_from_a_tab", "Voice mode is ShellBot's own, not a tab's."), .L0, nil, nil, [])
        case _ where Broker.liveTools.contains(tool): out = liveTool(tool, id, caller, args)
        default: out = (Reply.fail(id, "not_implemented", "This tool is not available yet."), nil, nil, nil, [])
        }
        let (reply, tier, session, approval, apps) = out
        var refusal = reply.status
        if refusal == "not_in_tab", let note = caller.refusalNote { refusal = note }
        if let note = reply.logNote { refusal = note }
        var decision = reply.ok ? reply.status : "refused:" + refusal
        // typed text: how it went in and whether it arrived, one word each, for a step that failed too
        decision += TypingResult.logged(reply.result)
        // a step that ran without a panel only because the person chose "don't ask each step"
        if reply.ok, reply.result?["auto"] as? Bool == true { decision = "auto:" + decision }
        // asked because the target under the pointer could not be read (screen edge): a fixed word
        if reply.ok, reply.result?["unread"] as? Bool == true { decision += ":unread" }
        if reply.ok, reply.result?["no_name"] as? Bool == true { decision += ":no_name" }
        if reply.ok, reply.result?["page_key"] as? Bool == true { decision += ":page_key" }
        // a step that ran without a panel because the person's grant covered its kinds: the kinds, fixed words
        if reply.ok, let kinds = reply.result?["granted"] as? [String] { decision = "grant:" + decision + ":" + kinds.joined(separator: "+") }
        if reply.ok, tool == "voice", let action = reply.result?["action"] as? String { decision = "voice:" + action }   // a fixed word
        // "switched" adds the session id (matched to a pattern) and the score (a number): never the tab's name, which is free text
        if reply.ok, tool == "voice", reply.result?["action"] as? String == "switched" {
            if reply.result?["on"] as? Bool == true, let v = Broker.switchedArgs(args) {
                decision = "voice:switched:\(v.sid):" + String(format: "%.2f", v.score)
            } else {
                decision = "voice:switched_off"
            }
        }
        // voice mode reads the state once a second while it listens: a read decides nothing, so it is not an audit line
        if reply.ok, tool == "voice", reply.result?["action"] as? String == "state" { return reply }
        log?.record(caller: caller, tool: logTool, tier: tier?.description, decision: decision,
                    session: session, approval: approval, apps: apps, tmux: reply.tmux, target: reply.target)
        return reply
    }

    // MARK: tools

    func summary(_ s: Session) -> [String: Any] {
        ["id": s.id, "ai": s.ai.rawValue, "verified": s.verified, "apps": s.apps, "mode": s.mode.rawValue,
         "foreground_allowed": s.foregroundAllowed, "live": s.live, "free_run": s.freeRun, "full_trust": s.fullTrust, "background": s.background,
         "seconds_left": max(0, Int(s.expiresAt - now()))]
    }

    private func status(_ id: Any?, _ caller: CallerInfo) -> Reply {
        let session = policy.session(for: caller.pane)
        var pending: Any = NSNull()
        var handoff: Any = NSNull()
        if let pane = caller.pane {
            pending = policy.pendingApprovals().first { $0.pane == pane }?.id ?? NSNull()
            handoff = policy.openHandoffs(for: pane).first?.id ?? NSNull()
        }
        let result: [String: Any] = [
            "version": Broker.version,
            "accessibility": services.accessibility,
            "screen_recording": services.screenRecording,
            "stop_key_ok": services.stopKeyOK,
            "caller": ["kind": caller.kind.rawValue, "ai": caller.ai.rawValue, "verified": caller.verified],
            "session": session.map { summary($0) } ?? NSNull(),
            "pending_approval": pending,
            "pending_handoff": handoff,
            "limit": limitInfo(caller.pane),
            "grant": policy.grant(for: caller.pane).map { grantInfo($0) } ?? NSNull(),
            "last_grant": policy.lastEndedGrant(for: caller.pane).map { $0.json } ?? NSNull(),
        ]
        return Reply(id: id, ok: true, status: "ok", result: result, error: nil)
    }

    /// Which limit holds this pane back right now, or null.
    private func limitInfo(_ pane: PaneIdentity?) -> Any {
        guard let l = policy.activeLimit(for: pane) else { return NSNull() }
        return ["code": l.code, "seconds_left": l.secondsLeft] as [String: Any]
    }

    private func sessionRequest(_ id: Any?, _ caller: CallerInfo, _ args: [String: Any])
        -> Out {
        var tmuxHash: String?
        func refuse(_ code: String, _ msg: String, _ apps: [String] = [], note: String? = nil) -> Out {
            var r = Reply.fail(id, code, msg)
            r.logNote = note
            r.tmux = tmuxHash
            return (r, .L0, nil, nil, apps)
        }
        guard let pane = caller.pane, caller.kind == .inTab else {
            return refuse("not_in_tab", "This request does not come from a ShellBot tab.")
        }
        if caller.ai == .unknown {
            return refuse("unknown_ai", "The helper could not recognise the AI program in this tab.")
        }
        let wantsLive = (args["live"] as? Bool) == true
        let wantsBackground = (args["background"] as? Bool) == true
        // A live request may name no app: it is then for the whole computer, and the window says so.
        guard let rawApps = args["apps"] as? [Any] ?? (wantsLive && args["apps"] == nil ? [] : nil),
              wantsLive || !rawApps.isEmpty, rawApps.count <= Broker.maxApps else {
            return refuse("bad_args", "\"apps\" must be a list of 1 to \(Broker.maxApps) bundle ids.")
        }
        var apps: [String] = []
        for item in rawApps {
            guard let s = item as? String, s.range(of: Broker.bundleIDPattern, options: .regularExpression) != nil else {
                return refuse("bad_args", "\"apps\" must hold bundle ids such as com.apple.Notes.")
            }
            if !apps.contains(s) { apps.append(s) }
        }
        if liveState.hasPending() {
            return refuse("busy", "A step is waiting for the person. Try again later.", apps)
        }
        var reason = ""
        if let r = args["reason"] {
            guard let s = r as? String else { return refuse("bad_args", "\"reason\" must be a string.", apps) }
            reason = s
        }
        // The program must be in a session of a real ShellBot tab, not one an AI opened itself.
        // Fresh lookup: a request that fails here does not use up the hourly limit.
        var sessionName = ""
        var tmuxSession = ""
        switch tabs.verify(caller, fresh: true) {
        case .ok(let name, let sid, let hash): sessionName = name; tmuxSession = sid; tmuxHash = hash
        case .notShellBotTab: return refuse("not_shellbot_tab", "This program is not in a ShellBot tab.", apps)
        case .clientPidRepeated:
            return refuse("not_shellbot_tab", "This program is not in a ShellBot tab.", apps, note: "client_pid_repeated")
        case .notShellBotTmux: return refuse("not_shellbot_tmux", "This tab is not served by ShellBot's tmux.", apps)
        case .tmuxChanged: return refuse("tmux_changed", Broker.tmuxChangedMessage, apps)
        case .unavailable: return refuse("tab_check_failed", "The helper could not check this tab with tmux.", apps)
        }
        // The internal sites the window will list: read now, and kept exactly as shown if Allow gives a grant.
        let listed: (sites: [SiteRule], ignored: [String]) = services.internalSitesText().map { GrantRules.parseSites($0) } ?? ([], [])
        switch policy.requestSession(pane: pane, ai: caller.ai, verified: caller.verified, tmuxSession: tmuxSession,
                                     apps: apps, reason: reason, live: wantsLive, binding: caller.binding, sites: listed.sites,
                                     background: wantsBackground) {
        case .refused(let code, let message):
            return refuse(code, message, apps)
        case .granted(let session, let grant):
            if session.live { syncStream() }
            var result: [String: Any] = ["session": summary(session), "grant": grantInfo(grant)]
            result["approval_id"] = NSNull()
            var reply = Reply(id: id, ok: true, status: "approved", result: result, error: nil)
            reply.tmux = tmuxHash
            reply.logNote = nil
            return (reply, .L0, session.id, grant.id, apps)
        case .created(let approval):
            // Everything on the panel comes from the helper's own lookups. The caller's strings are
            // used for exactly one thing: the "AI says" box.
            var fact = TmuxFact.same
            if let hash = tmuxHash, let store = trust {
                fact = TmuxFact.compare(last: store.read(), now: hash)
                pendingLock.lock(); pendingTmux[approval.id] = hash; pendingLock.unlock()
            }
            var model = PanelModel.make(caller: caller, paneFacts: services.paneFacts(for: caller), sessionName: sessionName,
                                        apps: services.lookupApps(bundleIDs: apps), reason: reason,
                                        languages: services.languages(), tmuxFact: fact)
            model.liveAsked = wantsLive
            model.grantOffered = approval.grantOffered
            model.grantSites = approval.sites
            model.grantSitesIgnored = listed.ignored.count
            model.backgroundAsked = approval.backgroundAsked
            services.presentPanel(panelId: approval.id, model: model, onResult: { [weak self] result in
                self?.applyPanelResult(approvalId: approval.id, result: result, caller: caller)
            }, onIgnored: { [weak self] why in
                self?.log?.record(caller: caller, tool: "panel", tier: nil, decision: "ignored:" + why,
                                  session: nil, approval: approval.id, apps: apps)
            })
            var reply = Reply(id: id, ok: true, status: "waiting_for_person",
                              result: ["approval_id": approval.id], error: nil)
            reply.tmux = tmuxHash
            return (reply, .L0, nil, approval.id, apps)
        }
    }

    /// The only way a session is born. `foreground` can only come from the panel's checkbox.
    func applyPanelResult(approvalId: String, result: PanelResult, caller: CallerInfo?) {
        let outcome: PanelOutcome
        switch result {
        case .allow(let fg, let live, let free, let grant, let background, let full):
            outcome = .allow(foreground: fg, live: live, freeMinutes: free, grant: grant, background: background, fullTrust: full)
        // .handBack belongs to a hand-over panel, .unanswered to a step's: here either would only ever mean "no"
        case .deny, .handBack, .unanswered: outcome = .deny
        }
        let approval = policy.approval(approvalId)
        let session = policy.resolve(approvalId: approvalId, outcome: outcome)
        pendingLock.lock()
        let hash = pendingTmux.removeValue(forKey: approvalId)
        pendingLock.unlock()
        guard let a = approval else { return }
        // Only an approval writes the store; a denial or a closed panel leaves it alone.
        if session != nil, let h = hash { trust?.write(h) }
        if let s = session, s.live { syncStream() }
        // A panel closed after its approval was already settled (it timed out, or ShellBot ended it) is not the
        // person's answer: resolve() ignored it, so the log must not call it a denial either.
        var decision: String
        if let s = session {
            decision = s.freeRun ? "approved:free=\(Int(((s.expiresAt - s.startedAt) / 60).rounded()))m" : "approved"
            if s.fullTrust { decision += ":full_trust" }
            if let g = policy.grant(of: s) {
                decision += ":grant=\(Int(((g.endsAt - g.createdAt) / 3600).rounded()))h:" + (g.kinds.isEmpty ? "none" : g.kinds.sorted().map { $0.rawValue }.joined(separator: "+"))
                    + ":sites=\(g.sites.count)"
            }
        }
        else if a.state != .pending { decision = "closed_after_" + "\(a.state)" }
        else { decision = outcome == .deny ? "denied" : "ignored" }
        log?.record(caller: caller, tool: "panel", tier: nil, decision: decision,
                    session: session?.id, approval: approvalId, apps: a.apps, tmux: hash)
    }

    private func wait(_ id: Any?, _ caller: CallerInfo, _ args: [String: Any])
        -> Out {
        if let handoffId = args["handoff_id"] as? String, args["approval_id"] == nil {
            return waitHandoff(id, caller, handoffId)
        }
        if let stepId = args["approval_id"] as? String, stepId.hasPrefix(LiveState.stepPrefix), args["handoff_id"] == nil {
            return waitStep(id, caller, stepId)
        }
        guard let approvalId = args["approval_id"] as? String, args["handoff_id"] == nil else {
            return (Reply.fail(id, "bad_args", "Give exactly one of \"approval_id\" or \"handoff_id\"."), .L0, nil, nil, [])
        }
        switch policy.wait(approvalId: approvalId, pane: caller.pane, timeout: waitLimit) {
        case .notFound:
            return (Reply.fail(id, "unknown_approval", "No such approval."), .L0, nil, nil, [])
        case .forbidden:
            return (Reply.fail(id, "not_your_approval", "Only the tab that asked can wait on this approval."), .L0, nil, approvalId, [])
        case .stillWaiting:
            return (Reply(id: id, ok: true, status: "still_waiting", result: ["approval_id": approvalId], error: nil),
                    .L0, nil, approvalId, [])
        case .approved(let session):
            var result: [String: Any] = ["approval_id": approvalId]
            if let s = session { result["session"] = summary(s) }
            return (Reply(id: id, ok: true, status: "approved", result: result, error: nil), .L0, session?.id, approvalId, [])
        case .denied:
            return (Reply.fail(id, "denied", "The person denied the request. Stop; do not try another way."), .L0, nil, approvalId, [])
        case .stopped:
            return (Broker.stoppedReply(id), .L0, nil, approvalId, [])
        case .cancelled:
            return (Broker.cancelledReply(id), .L0, nil, approvalId, [])
        case .expired:
            return (Reply.fail(id, "expired", "Nobody answered: the time ran out, the session ended, or the screen locked, the Mac slept or ShellBot closed. The request is void."), .L0, nil, approvalId, [])
        }
    }

    private func appsTool(_ id: Any?, _ caller: CallerInfo) -> Out {
        func refuse(_ code: String, _ msg: String, _ sid: String? = nil) -> Out {
            (Reply.fail(id, code, msg), .L1, sid, nil, [])
        }
        if !services.stopKeyOK {
            return refuse("stop_key_unavailable", "The stop key could not be registered, so nothing past L0 is allowed.")
        }
        guard caller.kind == .inTab, caller.pane != nil else {
            return refuse("not_in_tab", "This request does not come from a ShellBot tab.")
        }
        guard let session = policy.session(for: caller.pane) else {
            return refuse("no_session", "This tab has no live session. Use session_request first.")
        }
        if let refused = liveSessionRefusal(id, caller, session, tier: .L1) { return refused }
        switch policy.allowed(tier: .L1, session: session, mode: session.mode) {
        case .allow: break
        case .refuse(let why): return refuse(why, "Refused.", session.id)
        case .frozen: return refuse("frozen", "An approval or a hand-over to the person is open.", session.id)
        case .needsApproval: return refuse("needs_approval", "Needs approval.", session.id)
        }
        let running = services.runningApps(bundleIDs: Set(session.apps))
        let list: [[String: Any]] = running.map {
            ["name": $0.name, "bundle_id": $0.bundleID, "pid": Int($0.pid), "active": $0.active]
        }
        return (Reply(id: id, ok: true, status: "ok", result: ["apps": list], error: nil), .L1, session.id, nil, session.apps)
    }

    /// Ends one pane's session and closes the panels of what it had open (approvals and hand-overs). `byCaller`: its AI asked for it.
    @discardableResult
    func endPane(_ pane: PaneIdentity, byCaller: Bool = false) -> Bool {
        let pending = policy.pendingApprovals().filter { $0.pane == pane }
        let handoffs = policy.openHandoffs(for: pane)
        let had = policy.stop(pane: pane, byCaller: byCaller)
        for a in pending { services.dismissPanel(panelId: a.id) }
        for h in handoffs { services.dismissPanel(panelId: h.id) }
        for step in liveState.cancel(pane: pane, byCaller: byCaller) { services.dismissPanel(panelId: step) }
        liveState.forget(pane: pane)
        syncStream()
        return had
    }

    /// The checks every call inside a live session makes before it goes on (the tab is still a real ShellBot
    /// tab, the AI is the one the session was given to). nil: all fine.
    func liveSessionRefusal(_ id: Any?, _ caller: CallerInfo, _ session: Session, tier: Tier) -> Out? {
        func refuse(_ code: String, _ msg: String) -> Out { (Reply.fail(id, code, msg), tier, session.id, nil, []) }
        switch tabs.verify(caller, fresh: false) {
        case .ok: break
        case .clientPidRepeated:
            endPane(session.pane)
            var r = refuse("not_shellbot_tab", "This program is no longer in a ShellBot tab. The session is over.")
            r.0.logNote = "client_pid_repeated"
            return r
        case .notShellBotTab:
            endPane(session.pane)
            return refuse("not_shellbot_tab", "This program is no longer in a ShellBot tab. The session is over.")
        case .notShellBotTmux: return refuse("not_shellbot_tmux", "This tab is not served by ShellBot's tmux.")
        case .tmuxChanged: return refuse("tmux_changed", Broker.tmuxChangedMessage)
        case .unavailable: return refuse("tab_check_failed", "The helper could not check this tab with tmux.")
        }
        if caller.ai != session.ai { return refuse("ai_mismatch", "The AI program in this tab is not the one the session was given to.") }
        return nil
    }

    /// L0: "please take over". Needs a live session of this pane. The panel is built like the approval panel
    /// (the helper's own facts, the AI's words in the "AI says" box); its one button hands the session back.
    /// Not a session request: it counts toward no limit and starts no cooldown.
    private func askHuman(_ id: Any?, _ caller: CallerInfo, _ args: [String: Any]) -> Out {
        func refuse(_ code: String, _ msg: String, _ sid: String? = nil) -> Out { (Reply.fail(id, code, msg), .L0, sid, nil, []) }
        guard let pane = caller.pane, caller.kind == .inTab else {
            return refuse("not_in_tab", "This request does not come from a ShellBot tab.")
        }
        guard let session = policy.session(for: pane) else {
            return refuse("no_session", "This tab has no live session. Use session_request first.")
        }
        guard let reason = args["reason"] as? String, !reason.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return refuse("bad_args", "\"reason\" is required: one line that says what the person has to do.", session.id)
        }
        if let refused = liveSessionRefusal(id, caller, session, tier: .L0) { return refused }
        var sessionName = ""
        if case .ok(let name, _, _) = tabs.verify(caller, fresh: false) { sessionName = name }
        let handoff: Handoff
        switch policy.openHandoff(pane: pane, session: session) {
        case .refused(let code, let message): return refuse(code, message, session.id)
        case .created(let h): handoff = h
        }
        let model = PanelModel.make(caller: caller, paneFacts: services.paneFacts(for: caller), sessionName: sessionName,
                                    apps: services.lookupApps(bundleIDs: session.apps),
                                    reason: String(reason.prefix(Broker.reasonLimit)), languages: services.languages(),
                                    kind: .handoff)
        services.presentPanel(panelId: handoff.id, model: model, onResult: { [weak self] _ in
            self?.applyHandoffResult(handoff.id, caller: caller)
        }, onIgnored: { [weak self] why in
            self?.log?.record(caller: caller, tool: "panel", tier: nil, decision: "ignored:" + why,
                              session: session.id, approval: handoff.id, apps: session.apps)
        })
        // The log's `approval` field carries the hand-over id (h-...): the fields stay the fixed set.
        return (Reply(id: id, ok: true, status: "waiting_for_person", result: ["handoff_id": handoff.id], error: nil),
                .L0, session.id, handoff.id, session.apps)
    }

    /// The person clicked, or closed the panel. Never a cooldown.
    func applyHandoffResult(_ handoffId: String, caller: CallerInfo?) {
        let h = policy.handoff(handoffId)
        guard policy.resolveHandoff(handoffId), let handoff = h else { return }
        log?.record(caller: caller, tool: "panel", tier: nil, decision: "handed_back",
                    session: handoff.sessionId, approval: handoffId, apps: [])
    }

    private func waitHandoff(_ id: Any?, _ caller: CallerInfo, _ handoffId: String) -> Out {
        switch policy.waitHandoff(id: handoffId, pane: caller.pane, timeout: waitLimit) {
        case .notFound:
            return (Reply.fail(id, "unknown_handoff", "No such hand-over."), .L0, nil, nil, [])
        case .forbidden:
            return (Reply.fail(id, "not_your_handoff", "Only the tab that asked can wait on this hand-over."), .L0, nil, handoffId, [])
        case .stillWaiting:
            return (Reply(id: id, ok: true, status: "still_waiting", result: ["handoff_id": handoffId], error: nil), .L0, nil, handoffId, [])
        case .handedBack:
            return (Reply(id: id, ok: true, status: "handed_back", result: ["handoff_id": handoffId], error: nil), .L0, nil, handoffId, [])
        case .cancelled:
            return (Broker.cancelledReply(id), .L0, nil, handoffId, [])
        case .stopped:
            return (Broker.stoppedReply(id, handoff: true), .L0, nil, handoffId, [])
        case .ended:
            var r = Reply.fail(id, "expired", "The session ended while the person had this tab (time, a screen lock, sleep, or ShellBot or the tab closed). They did not hand it back.")
            r.result = ["handoff_over": true]
            return (r, .L0, nil, handoffId, [])
        }
    }

    private func stop(_ id: Any?, _ caller: CallerInfo) -> Out {
        guard let pane = caller.pane, caller.kind == .inTab else {
            return (Reply.fail(id, "not_in_tab", "This request does not come from a ShellBot tab."), .L0, nil, nil, [])
        }
        let sid = policy.session(for: pane)?.id
        let had = endPane(pane, byCaller: true)
        if had { noteEnd("stopped") }
        return (Reply(id: id, ok: true, status: "stopped", result: ["had_session": had], error: nil), .L0, sid, nil, [])
    }

    /// The `voice` tool. "stop": every session ends (as with the stop key, but no cooldown: the person stopped by voice,
    /// they did not say no). "state": the number of sessions and why they last ended, nothing else (no apps, no screen).
    /// "waiting": the banner's fixed phrase. "switched": the person switched ShellBot's own tab by voice, which only changes the words
    /// of a refusal on ShellBot's app (see `blockedAppMessage`); it starts, extends and allows nothing.
    private func voiceTool(_ id: Any?, _ args: [String: Any]) -> Out {
        switch args["action"] as? String {
        case "stop":
            let had = policy.sessionCount
            endAll(reason: "voice_stop", personDenied: false)
            return (Reply(id: id, ok: true, status: "ok", result: ["action": "stop", "ended": had], error: nil), .L0, nil, nil, [])
        case "state":
            endLock.lock(); let end = lastEnd; endLock.unlock()
            return (Reply(id: id, ok: true, status: "ok",
                          result: ["action": "state", "sessions": policy.sessionCount, "end_reason": end.0, "end_seq": end.1],
                          error: nil), .L0, nil, nil, [])
        case "waiting":
            // The AI has stopped and the person's next sentence is awaited: the red banner says so until a step, "on": false, or
            // the end of the session. The phrase is fixed and its minutes are the helper's own (never from the request).
            guard let on = args["on"] as? Bool else {
                return (Reply.fail(id, "bad_args", "\"on\" must be true or false."), .L0, nil, nil, [])
            }
            var result: [String: Any] = ["action": "waiting", "on": on, "shown": setWaiting(on)]
            // the phrase as shown and the seconds it counts down from: ShellBot repeats them on the voice bar's second row
            if result["shown"] as? Bool == true, let left = policy.liveSecondsLeft() {
                result["text"] = WaitingNote.phrase(zh: StepNote.isChinese(Locale.preferredLanguages), secondsLeft: left)
                result["seconds_left"] = Int(left.rounded(.down))
            }
            return (Reply(id: id, ok: true, status: "ok", result: result, error: nil), .L0, nil, nil, [])
        case "switched":
            // ShellBot itself switched the screen to another of its tabs because the person said so; speech still goes to the AI's
            // tab. The note only changes the words of a refusal on ShellBot's own app (`blockedAppMessage`): the step is refused as
            // before. The tab's name and the score are checked here, and only the sid and the score ever reach the audit log.
            // no "on" means on; "on": false clears it
            var on = true
            if let given = args["on"] {
                guard let b = given as? Bool else { return (Reply.fail(id, "bad_args", "\"on\" must be true or false."), .L0, nil, nil, []) }
                on = b
            }
            if on {
                guard let v = Broker.switchedArgs(args) else {
                    return (Reply.fail(id, "bad_args", "\"sid\" is letters, digits, _ or - (40 at most), \"tab\" a name and \"score\" a number from 0 to 1."), .L0, nil, nil, [])
                }
                setVoiceSwitched(v.tab)
            } else {
                setVoiceSwitched(nil)
            }
            return (Reply(id: id, ok: true, status: "ok", result: ["action": "switched", "on": on], error: nil), .L0, nil, nil, [])
        default:
            return (Reply.fail(id, "bad_args", "\"action\" is \"stop\", \"state\", \"waiting\" or \"switched\"."), .L0, nil, nil, [])
        }
    }

    /// The banner's "the AI is waiting" phrase on or off. On only counts while a live session exists (a session that comes later
    /// does not inherit it). Returns whether the phrase is up.
    @discardableResult
    func setWaiting(_ on: Bool) -> Bool {
        guard let live = live else { return false }
        guard on, let left = policy.liveSecondsLeft() else {
            if liveState.setWaiting(false, text: nil).change { live.setWaiting(nil) }
            return false
        }
        let text = WaitingNote.phrase(zh: StepNote.isChinese(Locale.preferredLanguages), secondsLeft: left)
        let r = liveState.setWaiting(true, text: text)
        if r.change { live.setWaiting(text) }
        return true
    }

    /// The minutes in the phrase follow the session's own clock.
    private func refreshWaiting() {
        if liveState.waiting { setWaiting(true) }
    }

    // MARK: lifecycle events

    /// The Stop button on the red banner: the same end as the stop key, cooldown included. Stopping is always safe, so nothing
    /// gates it; the AI cannot reach the button (the banner is one of the helper's own panels, which its pointer steps refuse).
    func stopFromBanner() { endAll(reason: "banner_stop", personDenied: true) }

    /// Stop key, the banner's Stop button (both with personDenied: true, so the cooldown starts), sleep, screen lock.
    /// The system's sleep notices (sleep, display sleep, fast user switch) all end as "sleep": the summaries, the audit log
    /// and voice mode know that word, not the notices' own names.
    static let sleepNotices: Set<String> = ["NSWorkspaceWillSleepNotification", "NSWorkspaceScreensDidSleepNotification",
                                            "NSWorkspaceSessionDidResignActiveNotification"]
    static func endReason(notice: String) -> String { sleepNotices.contains(notice) ? "sleep" : notice }

    /// What `wait` says of a request, a step or a hand-over the person's stop ended: denied, with "stopped" so the AI is told which.
    static func stoppedReply(_ id: Any?, handoff: Bool = false) -> Reply {
        var r = Reply.fail(id, "denied", "The person stopped it (the stop key, a Stop button or by voice). Stop; do not try another way.")
        r.result = handoff ? ["stopped": true, "handoff_over": true] : ["stopped": true]
        return r
    }

    /// What `wait` says of a request, a step or a hand-over the AI's own mac_stop ended: void, with "cancelled". Its status is the
    /// one for "nobody answered", which a gateway that does not know the mark words rightly too: nobody said no.
    static func cancelledReply(_ id: Any?) -> Reply {
        var r = Reply.fail(id, "expired", "You ended this yourself with mac_stop before the person answered, so it is void. Nobody said no.")
        r.result = ["cancelled": true]
        return r
    }

    func endAll(reason: String, personDenied: Bool) {
        let pending = policy.pendingApprovals()
        let handoffs = policy.openHandoffs()
        let ended = policy.endAll(personDenied: personDenied, reason: reason)
        noteEnd(reason)
        for a in pending { services.dismissPanel(panelId: a.id) }
        for h in handoffs { services.dismissPanel(panelId: h.id) }
        for step in liveState.cancel(pane: nil, stopped: PolicyEngine.stopsByPerson(reason, personDenied: personDenied)) { services.dismissPanel(panelId: step) }
        liveState.forgetAll()
        syncStream()
        log?.record(caller: nil, tool: "end_all", tier: nil,
                    decision: "\(reason):sessions=\(ended.sessions),approvals=\(ended.approvals)",
                    session: nil, approval: nil, apps: [])
        reportEndedGrants()
    }

    /// Each grant that ended: one log line (counts and bundle ids), its summary kept until the person closes it (it comes back
    /// at the next start if the helper ends first), and the window. Then the running journal and the badge follow.
    func reportEndedGrants() {
        let ended = policy.takeEndedGrants()
        if !ended.isEmpty, let p = journalSummaries { GrantJournal.write(GrantJournal.read(p) + ended, to: p) }
        for g in ended {
            log?.record(caller: nil, tool: "grant", tier: nil, decision: "grant_end:" + g.logText, session: nil, approval: g.id,
                        apps: g.stats.apps.keys.sorted())
            showSummary(g)
        }
        saveRunningGrants()
        syncGrantBadge()
    }

    private func showSummary(_ g: GrantSummary) {
        let strings = GrantStrings.choose(languages: services.languages())
        let ids = Set(g.stats.apps.keys).union(g.stats.covered.values.flatMap { $0.keys })
        var names: [String: String] = [:]
        for a in services.lookupApps(bundleIDs: ids.sorted()) { names[a.bundleID] = a.name ?? a.bundleID }
        let id = g.id
        services.presentGrantSummary(lines: strings.summaryLines(g) { names[$0] ?? $0 }, closeTitle: strings.close) { [weak self] in
            guard let p = self?.journalSummaries else { return }
            GrantJournal.write(GrantJournal.read(p).filter { $0.id != id }, to: p)
        }
    }

    /// At start: a grant the journal still holds as running ended with the helper (a crash, a kill, a relaunch): its grant_end
    /// line and its summary now. Then every summary not closed yet is shown again. Nothing is restored from the files.
    func recoverGrants() {
        guard let r = journalRunning, let p = journalSummaries else { return }
        let left = GrantJournal.read(r).map { $0.ending("helper_ended") }
        try? FileManager.default.removeItem(atPath: r)
        for g in left {
            log?.record(caller: nil, tool: "grant", tier: nil, decision: "grant_end:" + g.logText, session: nil, approval: g.id,
                        apps: g.stats.apps.keys.sorted())
        }
        let kept = GrantJournal.read(p)
        let pending = kept + left.filter { g in !kept.contains { $0.id == g.id } }
        GrantJournal.write(pending, to: p)
        for g in pending { showSummary(g) }
    }

    /// The running grants on disk, rewritten only when they changed (a step counted, a minute went by).
    func saveRunningGrants() {
        guard let r = journalRunning else { return }
        let list = policy.runningGrants().map { $0.summary }
        let d = GrantJournal.data(list)
        guard d != journalData else { return }
        journalData = d
        GrantJournal.write(list, to: r)
    }

    /// A grant whose AI program has ended (its pid gone or reused) ends: nothing can use it any more, and its badge goes.
    func endGrantsOfGoneAIs() {
        guard let alive = processAlive else { return }
        for (pane, b) in policy.grantBindings() where !alive(b.aiPid, b.aiStart) {
            if policy.endGrant(pane: pane, reason: "ai_gone") { noteEnd("ai_gone") }
        }
    }

    /// While any grant runs, a small badge with Stop is on every screen, session or not.
    func syncGrantBadge() {
        let running = policy.runningGrants()
        let strings = GrantStrings.choose(languages: services.languages())
        let text: String? = running.isEmpty ? nil
            : strings.badgeText(kinds: running.reduce(Set<GrantKind>()) { $0.union($1.summary.kinds) },
                                minutesLeft: ((running.map { $0.secondsLeft }.max() ?? 0) + 59) / 60, tabs: running.count)
        guard text != badgeText else { return }
        badgeText = text
        services.setGrantBadge(text: text, stopTitle: strings.badgeStop)
    }

    func grantInfo(_ g: Grant) -> [String: Any] {
        ["id": g.id, "apps": g.apps, "kinds": g.kinds.sorted().map { $0.rawValue }, "sites": g.sites.count,
         "background": g.background, "seconds_left": max(0, Int(g.endsAt - now()))]
    }

    /// ShellBot is gone (Lifetime.swift): everything ends as cancelled, with no cooldown, and the reason goes in the
    /// log. The caller exits the process afterwards.
    func shellBotGone() {
        endAll(reason: "shellbot_gone", personDenied: false)
        log?.record(caller: nil, tool: "helper", tier: nil, decision: ShellBotLifetime.goneNote,
                    session: nil, approval: nil, apps: [])
    }

    /// About once a second: expire approvals and sessions, close panels that timed out.
    func tick() {
        for event in policy.tick() {
            switch event {
            case .approvalExpired(let id):
                services.dismissPanel(panelId: id)
                log?.record(caller: nil, tool: "panel", tier: nil, decision: "expired", session: nil, approval: id, apps: [])
            case .sessionExpired(let sid):
                noteEnd("expired")
                log?.record(caller: nil, tool: "session", tier: nil, decision: "expired", session: sid, approval: nil, apps: [])
            case .handoffEnded(let id):
                services.dismissPanel(panelId: id)
                log?.record(caller: nil, tool: "panel", tier: nil, decision: "handed_back:session_expired", session: nil, approval: id, apps: [])
            }
        }
        for step in liveState.expire(now: now(), after: policy.limits.approvalTimeout) {
            services.dismissPanel(panelId: step)
            log?.record(caller: nil, tool: "panel", tier: nil, decision: "expired", session: nil, approval: step, apps: [])
        }
        endGrantsOfGoneAIs()
        reportEndedGrants()
        refreshWaiting()
        syncStream()
    }
}
