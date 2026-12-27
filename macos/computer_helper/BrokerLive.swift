import CoreGraphics
import Foundation

// Live mode (experimental), the request side: `look` / `watch` read the in-memory picture, the other live tools act with
// the mouse and keyboard. Every check runs here, in the helper, before anything is posted:
//   * a live session of the calling pane (the person ticked the live box in the panel; the AI can only ask for it);
//   * the tab is still a real ShellBot tab and the AI is the one the session was given to (liveSessionRefusal);
//   * no approval, step or hand-over is pending anywhere (then every action is frozen);
//   * the target is not one of the helper's own panels, and not a blocked app (System Settings, password apps, ShellBot);
//   * the person is not using the mouse or keyboard right now;
//   * the tier: the existing Tiering, and an unverified AI (pi, opencode) asks for every step. L3 shows a panel with the
//     helper's own picture of the target, and the step runs only after the person's hardware click on Allow.

/// What the helper remembers of a pane's newest look: coordinates and element ids of a step refer to it.
struct PaneLook {
    let seq: Int
    let at: TimeInterval
    let thumb: [UInt8]
    let frameW: Int
    let frameH: Int
    let display: CGRect
    let elements: [LiveElement]
}

/// Whether and how an action's reply carries the screen as it is after the action (the same picture a look gives).
struct AfterSpec {
    var enabled = true
    var maxEdge = 1280
    var elements = false

    init() {}

    /// `listedBefore`: the pane's last look listed elements. The screen after an action lists them too unless the request says
    /// otherwise, so an element step can follow on the new seq without another look.
    init(_ args: [String: Any], listedBefore: Bool = false) {
        enabled = (args["after"] as? Bool) != false
        let edge = (args["max_edge"] as? NSNumber)?.doubleValue ?? 1280
        maxEdge = Int(min(1600, max(512, edge)))
        elements = (args["elements"] as? Bool) ?? listedBefore
    }
}

final class PendingStep {
    enum State { case pending, running, done, denied, expired, failed }
    let id: String
    let pane: PaneIdentity
    let sessionId: String
    let op: LiveOp
    let point: CGPoint?
    let hit: HitInfo?
    /// What a lookup at `point` read when the step was asked: what the pointer's arrival is compared with (the same as `hit` for a
    /// pointer step; for press and set_text `hit` comes from the listed element, this from the point).
    let arrival: HitInfo?
    let createdAt: TimeInterval
    var audit: AuditTarget?
    var state: State = .pending
    /// "Hand it all over": what happens when nobody answers its panel (nil: it waits for the person as always).
    var trust: FullTrust.Outcome?
    /// The front app when the step was asked: a key or text that goes on by itself must still go to it.
    var frontAtAsk: pid_t?
    /// Nobody answered in time: a payment skipped, or (`autoAllowed`) a step that went on by itself.
    var unanswered = false
    var autoAllowed = false
    /// Denied by the person's stop while it waited, not in its window.
    var stopped = false
    /// Void because the AI ended its own session (mac_stop) while it waited.
    var cancelled = false
    var result: [String: Any] = [:]
    var error: String?
    /// What the action's reply carries of the screen after it (the request's `after`, `max_edge`, `elements`).
    var after = AfterSpec()
    /// What the AI says the step is for (StepNote.intent), for the banner only.
    var intent: String?
    /// A background step: performed by its element only, compared with the listed element (not with what covers it on screen).
    var background = false

    init(id: String, pane: PaneIdentity, sessionId: String, op: LiveOp, point: CGPoint?, hit: HitInfo?, arrival: HitInfo? = nil,
         createdAt: TimeInterval) {
        self.id = id
        self.pane = pane
        self.sessionId = sessionId
        self.op = op
        self.point = point
        self.hit = hit
        self.arrival = arrival
        self.createdAt = createdAt
    }

    var context: StepContext {
        var c = StepContext(point: background ? nil : point, expected: arrival, appPid: hit?.pid, appBundleID: hit?.bundleID, intent: intent)
        c.background = background
        return c
    }
}

final class LiveState {
    static let stepPrefix = "x-"
    let cond = NSCondition()
    private var looks: [PaneIdentity: PaneLook] = [:]
    private var steps: [String: PendingStep] = [:]
    var lastPermissionRequest: TimeInterval = -.infinity
    let queue = DispatchQueue(label: "shellbot.computer.steps")

    func look(_ pane: PaneIdentity) -> PaneLook? {
        cond.lock(); defer { cond.unlock() }
        return looks[pane]
    }

    /// Background looks: their own seq numbers (no frame behind them), and the app each pane last read.
    private var backgroundSeq = 1_000_000
    private var backgroundApps: [PaneIdentity: (pid: Int32, bundle: String)] = [:]

    func nextBackgroundSeq() -> Int {
        cond.lock(); defer { cond.unlock() }
        backgroundSeq += 1
        return backgroundSeq
    }

    func backgroundApp(_ pane: PaneIdentity) -> (pid: Int32, bundle: String)? {
        cond.lock(); defer { cond.unlock() }
        return backgroundApps[pane]
    }

    func setBackgroundApp(_ pane: PaneIdentity, _ app: (pid: Int32, bundle: String)) {
        cond.lock(); backgroundApps[pane] = app; cond.unlock()
    }

    func setLook(_ pane: PaneIdentity, _ look: PaneLook) {
        cond.lock(); looks[pane] = look; cond.unlock()
    }

    /// The frame at the end of a pane's last action (its sequence number and thumbnail): what `watch` compares against when it
    /// is newer than the pane's last look.
    private var actions: [PaneIdentity: (seq: Int, thumb: [UInt8])] = [:]
    /// The banner says "the AI is waiting" (voice mode asked for it), and the text it was last given.
    private var waitingOn = false
    private var waitingShown: String?

    func action(_ pane: PaneIdentity) -> (seq: Int, thumb: [UInt8])? {
        cond.lock(); defer { cond.unlock() }
        return actions[pane]
    }

    func setAction(_ pane: PaneIdentity, _ frame: LiveFrame?) {
        cond.lock()
        if let f = frame { actions[pane] = (f.seq, f.thumb) }
        cond.unlock()
    }

    var waiting: Bool {
        cond.lock(); defer { cond.unlock() }
        return waitingOn
    }

    /// Turns the waiting state on or off; returns the text to show now (nil: nothing to change on the banner).
    func setWaiting(_ on: Bool, text: String?) -> (change: Bool, text: String?) {
        cond.lock(); defer { cond.unlock() }
        if !on {
            let was = waitingOn
            waitingOn = false
            waitingShown = nil
            return (was, nil)
        }
        waitingOn = true
        if waitingShown == text { return (false, text) }
        waitingShown = text
        return (true, text)
    }

    func forget(pane: PaneIdentity) {
        cond.lock(); looks.removeValue(forKey: pane); actions.removeValue(forKey: pane); cond.unlock()
    }

    func forgetAll() {
        cond.lock(); looks.removeAll(); actions.removeAll(); panelCounts.removeAll(); cond.unlock()
    }

    private var lastTargets: [String: String] = [:]
    private var panelCounts: [String: Int] = [:]

    /// A step panel is about to be shown in `session`: how many it has shown now, this one included. A new session starts at 0.
    func countPanel(_ session: String) -> Int {
        cond.lock(); defer { cond.unlock() }
        panelCounts[session, default: 0] += 1
        return panelCounts[session] ?? 1
    }

    /// The app the session's last step acted on or asked about (bundle id), for the "target changed app" warning.
    func lastTarget(_ session: String) -> String? {
        cond.lock(); defer { cond.unlock() }
        return lastTargets[session]
    }

    func setLastTarget(_ session: String, _ bundle: String) {
        cond.lock(); lastTargets[session] = bundle; cond.unlock()
    }

    func hasPending() -> Bool {
        cond.lock(); defer { cond.unlock() }
        return steps.values.contains { $0.state == .pending || $0.state == .running }
    }

    func add(_ step: PendingStep) {
        cond.lock(); steps[step.id] = step; cond.unlock()
    }

    func step(_ id: String) -> PendingStep? {
        cond.lock(); defer { cond.unlock() }
        return steps[id]
    }

    /// Marks the pending steps of `pane` (nil: all) cancelled and returns their ids, for their panels to close. `stopped`: the
    /// person stopped it, which is a no; else (mac_stop, the tab is gone, a lock, sleep) nobody answered. `byCaller`: mac_stop.
    func cancel(pane: PaneIdentity?, stopped: Bool = false, byCaller: Bool = false) -> [String] {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        var ids: [String] = []
        for s in steps.values where s.state == .pending && (pane == nil || s.pane == pane) {
            s.state = stopped ? .denied : .expired
            s.stopped = stopped
            s.cancelled = byCaller
            ids.append(s.id)
        }
        return ids
    }

    func expire(now: TimeInterval, after limit: TimeInterval) -> [String] {
        cond.lock(); defer { cond.unlock(); cond.broadcast() }
        var ids: [String] = []
        for s in steps.values where s.state == .pending && now - s.createdAt >= limit {
            s.state = .expired
            ids.append(s.id)
        }
        // Settled steps are kept an hour for `wait`, then dropped.
        steps = steps.filter { $0.value.state == .pending || $0.value.state == .running || now - $0.value.createdAt < 3600 }
        return ids
    }

    func update(_ id: String, _ change: (PendingStep) -> Void) {
        cond.lock(); if let s = steps[id] { change(s) }; cond.unlock(); cond.broadcast()
    }
}

extension Broker {
    // MARK: permissions (the person's own "Grant permissions" button in ShellBot's settings)

    func permissionsTool(_ id: Any?, _ args: [String: Any]) -> Out {
        guard let action = args["action"] as? String else {
            return (Reply.fail(id, "bad_args", "\"action\" must be \"request\" or \"relaunch\"."), .L0, nil, nil, [])
        }
        switch action {
        case "request":
            guard let live = live else { return (Reply.fail(id, "not_available", "Not available."), .L0, nil, nil, []) }
            if live.accessibility && live.screenRecording {
                return (Reply(id: id, ok: true, status: "already_granted", result: [:], error: nil), .L0, nil, nil, [])
            }
            let t = now()
            liveState.cond.lock()
            let recent = t - liveState.lastPermissionRequest < 20
            if !recent { liveState.lastPermissionRequest = t }
            liveState.cond.unlock()
            if recent { return (Reply.fail(id, "rate_limited", "Asked less than 20 seconds ago."), .L0, nil, nil, []) }
            DispatchQueue.main.async { live.requestPermissions() }
            return (Reply(id: id, ok: true, status: "requested", result: [:], error: nil), .L0, nil, nil, [])
        case "relaunch":
            if isBusy { return (Reply.fail(id, "busy", "A session, approval or step is still live."), .L0, nil, nil, []) }
            let quit = onRelaunch
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { quit?() }
            return (Reply(id: id, ok: true, status: "relaunching", result: [:], error: nil), .L0, nil, nil, [])
        default:
            return (Reply.fail(id, "bad_args", "\"action\" must be \"request\" or \"relaunch\"."), .L0, nil, nil, [])
        }
    }

    // MARK: stream

    /// Streams only while a live session exists; the banner says so on every screen.
    func syncStream() {
        guard let live = live else { return }
        let want = policy.hasLiveSession()
        if want && !live.streaming {
            live.startStream()
            live.setBanner(true)
        } else if !want && live.streaming {
            live.stopStream()
            live.setBanner(false)
        }
        // No live session: no "the AI is waiting" phrase either, and a session that comes later does not inherit it.
        if !want, liveState.setWaiting(false, text: nil).change { live.setWaiting(nil) }
    }

    // MARK: the live tools

    func liveTool(_ tool: String, _ id: Any?, _ caller: CallerInfo, _ args: [String: Any]) -> Out {
        let isRead = tool == "look" || tool == "watch"
        let baseTier: Tier = isRead ? .L1 : .L2F
        func refuse(_ code: String, _ msg: String, _ sid: String? = nil) -> Out {
            (Reply.fail(id, code, msg), baseTier, sid, nil, [])
        }
        guard let live = live else { return refuse("not_available", "Live mode is not available in this helper.") }
        if !services.stopKeyOK {
            return refuse("stop_key_unavailable", "The stop key could not be registered, so nothing past L0 is allowed.")
        }
        guard caller.kind == .inTab, let pane = caller.pane else {
            return refuse("not_in_tab", "This request does not come from a ShellBot tab.")
        }
        guard let session = policy.session(for: pane) else {
            return refuse("no_session", "This tab has no live session. Use session_request first.")
        }
        if let refused = liveSessionRefusal(id, caller, session, tier: baseTier) { return refused }
        // A session the person's grant started without a window belongs to the program the grant was given to: a script the
        // AI runs, or anything else in this tab, neither looks nor acts in it.
        if session.byGrant && policy.grant(of: session)?.binding != caller.binding {
            return refuse("grant_other_program", "This session was started by the person's hand-over for another program in this tab. "
                          + "Ask for your own session with mac_request; the person decides in the window.", session.id)
        }
        guard session.live else {
            return refuse("not_live", "This session is not a live one. Ask again with live: true; the person decides in the panel.", session.id)
        }
        // Background mode: the named apps' own windows by their elements, nothing else (no pointer, no keys, no screen picture).
        if session.background && !["look", "press", "set_text"].contains(tool) {
            return refuse("background_only", "This is a background session: only mac_look with \"app\", mac_press and mac_set_text.", session.id)
        }
        // Reads go on while an approval is open (C6); a hand-over freezes this session's reads too.
        switch policy.allowed(tier: isRead ? .L1 : .L2F, session: session, mode: .foreground) {
        case .allow, .needsApproval: break
        case .frozen: return refuse("frozen", "An approval, a step or a hand-over is waiting for the person.", session.id)
        case .refuse(let why): return refuse(why, "Refused.", session.id)
        }
        // "focus_only" asks for less than a look: never answer it with more (a picture, a list), so it is refused where it cannot be kept.
        var focusOnly = false
        if let v = args["focus_only"] {
            guard let on = v as? Bool, session.background || !on else {
                return refuse("bad_args", "\"focus_only\" is true or false, and true only for mac_look with \"app\" in a background session.", session.id)
            }
            focusOnly = on
        }
        if isRead && session.background {
            return backgroundLook(id, pane, session, live, args, focusOnly: focusOnly)
        }
        if isRead {
            guard live.screenRecording else {
                return refuse("no_frame", "Screen Recording is not allowed for ShellBot Computer yet.", session.id)
            }
            return look(tool, id, pane, session, live, args)
        }
        if liveState.hasPending() {
            return refuse("frozen", "A step is waiting for the person.", session.id)
        }
        // A hand-over in ANY tab: the person may be typing a password into some app right now, so no tab's mouse or
        // keyboard step runs until it is handed back (policy.allowed only freezes the tab that asked).
        if !policy.openHandoffs().isEmpty {
            return refuse("frozen", "A hand-over to the person is open.", session.id)
        }
        guard live.accessibility else {
            return refuse("no_accessibility", "Accessibility is not allowed for ShellBot Computer yet.", session.id)
        }
        let out = act(tool, id, caller, pane, session, live, args)
        // A grant's count for its summary: each step done (with the kinds it covered), asked or refused, and where.
        if session.grantId != nil {
            let reply = out.0
            let app = reply.target?.app ?? ""
            if reply.ok && reply.status == "done" {
                let kinds = ((reply.result?["granted"] as? [String]) ?? []).compactMap { GrantKind(rawValue: $0) }
                policy.recordGrantStep(session: session, .done(app: app, covered: Set(kinds)))
            } else if reply.status == "waiting_for_person" {
                policy.recordGrantStep(session: session, .asked(app: app))
            } else if !reply.ok {
                policy.recordGrantStep(session: session, .refused(app: app))
            }
        }
        return out
    }

    // MARK: background mode

    /// A background look: one named app's own window, by its elements, wherever it is and whatever covers it. No picture.
    /// `focusOnly`: the kind of the field that has that app's focus and nothing else. The window's title and elements are not read,
    /// and the tab's last look stays as it was (there is nothing here to act on).
    private func backgroundLook(_ id: Any?, _ pane: PaneIdentity, _ session: Session, _ live: LiveBackend, _ args: [String: Any],
                                focusOnly: Bool) -> Out {
        func refuse(_ code: String, _ msg: String) -> Out { (Reply.fail(id, code, msg), .L1, session.id, nil, []) }
        guard let app = args["app"] as? String, app.range(of: Broker.bundleIDPattern, options: .regularExpression) != nil,
              LiveRules.inScope(bundleID: app, apps: session.apps) else {
            return refuse("bad_args", "In background mode give \"app\": one of the apps the window named (\(session.apps.joined(separator: ", "))).")
        }
        if LiveRules.isBlocked(bundleID: app) { return refuse("blocked_app", blockedAppMessage(app)) }
        guard live.accessibility else { return refuse("no_accessibility", "Accessibility is not allowed for ShellBot Computer yet.") }
        guard let pid = live.pid(bundleID: app) else { return refuse("app_not_found", "That app is not running. Ask the person to open it.") }
        if live.frontApp()?.pid == pid { return backgroundStop(pane, refuse) }
        if LiveRules.category(bundleID: app) == .browser { live.openPageNames(pid: pid, wait: true) }
        if focusOnly {
            var only: [String: Any] = ["background": true, "focus_only": true, "app": ["bundle_id": app]]
            if let f = live.appFocus(pid: pid), LiveRules.isRole(f.role) {
                // whether it can be edited is read for a web area only; for any other kind it is not said
                only["focus"] = f.role == "AXWebArea" ? ["role": f.role, "editable": f.editable] as [String: Any] : ["role": f.role]
            }
            return (Reply(id: id, ok: true, status: "ok", result: only, error: nil), .L1, session.id, nil, [])
        }
        liveState.setBackgroundApp(pane, (pid, app))
        var result: [String: Any] = [:]
        backgroundList(&result, pane: pane, pid: pid, bundle: app, live: live)
        // in a mail or chat app: where the focus is, by its kind only (a message being written, or one being read)
        if LiveRules.category(bundleID: app) == .communication, let f = live.appFocus(pid: pid), LiveRules.isRole(f.role) {
            result["focus"] = ["role": f.role, "editable": f.editable] as [String: Any]
        }
        return (Reply(id: id, ok: true, status: "ok", result: result, error: nil), .L1, session.id, nil, [])
    }

    /// The app's elements with a new seq (the pane's look), as a look's or a step's result: no picture, no coordinates.
    private func backgroundList(_ result: inout [String: Any], pane: PaneIdentity, pid: Int32, bundle: String, live: LiveBackend) {
        let (title, items) = live.appElements(pid: pid, limit: 150)
        let seq = liveState.nextBackgroundSeq()
        liveState.setLook(pane, PaneLook(seq: seq, at: now(), thumb: [], frameW: 0, frameH: 0, display: .zero, elements: items))
        result["background"] = true
        result["frame"] = ["seq": seq, "changed": true] as [String: Any]
        result["window_title"] = String(title.prefix(120))
        result["app"] = ["bundle_id": bundle, "pid": Int(pid)] as [String: Any]
        result["elements"] = items.enumerated().map { (i, e) -> [String: Any] in ["id": i + 1, "role": e.role, "title": e.title, "value": e.value] }
    }

    /// The app this tab works on in the background came to the front: the person is in it now, so the session ends.
    private func backgroundStop(_ pane: PaneIdentity, _ refuse: (String, String) -> Out) -> Out {
        if endPane(pane) { noteEnd("background_target_front") }
        return refuse("background_target_front", "The app you work on in the background came to the front, so the session ended. "
                      + "The person is using it: ask them before asking for a new session.")
    }

    /// The text of a "blocked_app" refusal. Every refusal of ShellBot's own bundle comes through here: while the person has switched
    /// the screen to one of ShellBot's tabs by voice, the AI is told that and to wait, instead of the general text that makes it
    /// retry or ask. The step is refused either way; only the words differ, and only for ShellBot.
    func blockedAppMessage(_ bundle: String?) -> String {
        if LiveRules.isShellBot(bundleID: bundle), let tab = voiceSwitchedTab() {
            return "The person switched the screen to ShellBot's tab \"\(tab)\" by voice, so nothing was done. "
                + "Stop and wait for their next sentence; do not retry or look again until they speak."
        }
        return "Live steps never touch this app (system settings, passwords, remote desktop, VPN or ShellBot itself). Ask the person."
    }

    private func number(_ v: Any?) -> Double? {
        if let d = v as? Double { return d }
        if let i = v as? Int { return Double(i) }
        if let n = v as? NSNumber { return n.doubleValue }
        return nil
    }

    private func look(_ tool: String, _ id: Any?, _ pane: PaneIdentity, _ session: Session, _ live: LiveBackend,
                      _ args: [String: Any]) -> Out {
        let maxEdge = Int(min(1600, max(512, number(args["max_edge"]) ?? 1280)))
        let prev = liveState.look(pane)
        if !live.streaming { syncStream() }
        live.openPageNames(wait: (args["elements"] as? Bool) != false)
        var frame = live.latest() ?? live.waitForChange(than: nil, timeout: 2.0)
        var status = "ok"
        if tool == "watch" {
            let timeout = min(20, max(1, number(args["timeout"]) ?? 8))
            // Against the frame at the end of the last action when that is newer than the last look, else the last look,
            // else the latest frame: a change that came before this call must not be waited for again.
            let did = liveState.action(pane)
            let base = LiveRules.watchBaseline(lookSeq: prev?.seq, lookThumb: prev?.thumb, actionSeq: did?.seq,
                                               actionThumb: did?.thumb, latest: frame?.thumb)
            if let changed = live.waitForChange(than: base, timeout: timeout) {
                frame = changed
            } else {
                status = "unchanged"
                frame = live.latest() ?? frame
            }
        }
        guard let f = frame,
              let result = screenResult(f, pane: pane, live: live, maxEdge: maxEdge, elements: (args["elements"] as? Bool) != false,
                                        elementsKey: true, ocr: (args["ocr"] as? Bool) == true, changedFrom: prev?.thumb) else {
            return (Reply.fail(id, "no_frame", "The screen picture is not ready yet; try again in a second."), .L1, session.id, nil, [])
        }
        return (Reply(id: id, ok: true, status: status, result: result, error: nil), .L1, session.id, nil, [])
    }

    /// The picture of `f` with its facts (front app, screen, elements, OCR), and the pane's new look: the seq in it is what the
    /// next step's coordinates and element ids refer to. Shared by look / watch and by the screen an action carries after it.
    /// `changedFrom` is the thumbnail the frame's `changed` flag compares against (nil: changed).
    private func screenResult(_ f: LiveFrame, pane: PaneIdentity, live: LiveBackend, maxEdge: Int, elements wanted: Bool,
                              elementsKey: Bool, ocr: Bool, changedFrom: [UInt8]?) -> [String: Any]? {
        guard let j = live.jpeg(f, maxEdge: maxEdge) else { return nil }
        var items: [LiveElement] = []
        var title = ""
        if wanted { (title, items) = live.elements(within: f.display, limit: 150) }
        let changed = changedFrom.map { LiveRules.changed($0, f.thumb) } ?? true
        liveState.setLook(pane, PaneLook(seq: f.seq, at: now(), thumb: f.thumb, frameW: j.width, frameH: j.height,
                                         display: f.display, elements: items))
        var result: [String: Any] = [
            "frame": ["seq": f.seq, "at": f.at, "width": j.width, "height": j.height,
                      "jpeg_b64": j.data.base64EncodedString(), "changed": changed] as [String: Any],
        ]
        if wanted || elementsKey { result["window_title"] = title }
        if let app = live.frontApp() {
            result["front_app"] = ["name": app.name, "bundle_id": app.bundleID, "pid": Int(app.pid)] as [String: Any]
        }
        let screens = live.displays()
        if let i = screens.firstIndex(of: f.display) { result["screen"] = ["index": i + 1, "of": screens.count] }
        if wanted || elementsKey {
            result["elements"] = items.enumerated().map { (i, e) -> [String: Any] in
                let r = LiveRules.toFrame(e.frame, frameW: j.width, frameH: j.height, display: f.display)
                return ["id": i + 1, "role": e.role, "title": e.title, "value": e.value,
                        "x": Int(r.minX), "y": Int(r.minY), "w": Int(r.width), "h": Int(r.height)]
            }
        }
        if ocr {
            result["ocr"] = live.ocr(f).map { o -> [String: Any] in
                let r = LiveRules.toFrame(o.rect, frameW: j.width, frameH: j.height, display: f.display)
                return ["text": o.text, "x": Int(r.minX), "y": Int(r.minY), "w": Int(r.width), "h": Int(r.height)]
            }
        }
        return result
    }

    /// An action has just been performed: remember the frame it ended on (for `watch`) and, unless the request opted out, wait
    /// for the screen to settle and add its picture to `result` like a look would (same `frame`, front app, screen; the
    /// elements only when asked). The picture becomes the pane's look, so the next pointer step can use its seq. Nothing is added
    /// when the session ended meanwhile or no picture could be had (`after_unavailable`).
    func attachScreenAfter(_ result: inout [String: Any], pane: PaneIdentity, sessionId: String, live: LiveBackend,
                           spec: AfterSpec, before: LiveFrame?, actionAt: TimeInterval) {
        liveState.setAction(pane, live.latest())
        guard spec.enabled else { return }
        if let s = policy.session(for: pane), s.id == sessionId, s.background {
            if let app = liveState.backgroundApp(pane) { backgroundList(&result, pane: pane, pid: app.pid, bundle: app.bundle, live: live) }
            return
        }
        live.openPageNames(wait: spec.elements)
        guard policy.session(for: pane)?.id == sessionId, live.screenRecording,
              let f = live.settledFrame(after: actionAt, before: before?.thumb),
              policy.session(for: pane)?.id == sessionId,
              let screen = screenResult(f, pane: pane, live: live, maxEdge: spec.maxEdge, elements: spec.elements,
                                        elementsKey: false, ocr: false, changedFrom: before?.thumb) else {
            result["after_unavailable"] = true
            return
        }
        for (k, v) in screen where result[k] == nil { result[k] = v }   // open's own front_app (a bundle id) stays
    }

    /// A step is about to run: the banner's "the AI is waiting" phrase gives way (the step's own phrase takes over).
    private func stepStarting(_ live: LiveBackend) {
        if liveState.setWaiting(false, text: nil).change { live.setWaiting(nil) }
    }

    /// Builds the step, checks its target and tier, and runs it or asks the person.
    private func act(_ tool: String, _ id: Any?, _ caller: CallerInfo, _ pane: PaneIdentity, _ session: Session,
                     _ live: LiveBackend, _ args: [String: Any]) -> Out {
        var audit: AuditTarget?     // what the step acts on, once that is known
        func refuse(_ code: String, _ msg: String) -> Out {
            var r = Reply.fail(id, code, msg)
            r.target = audit
            return (r, .L2F, session.id, nil, [])
        }
        let paneLook = liveState.look(pane)
        // "pays": the AI says the step pays or moves money; it asks as a committing step, and under "hand it all over" it is a payment
        let pays = (args["pays"] as? Bool) == true
        let commit = (args["commit"] as? Bool) == true || pays

        func checkSeq() -> String? {
            let asked = number(args["seq"]).map { Int($0) }
            return LiveRules.seqProblem(asked: asked, lastLooked: paneLook?.seq, lastLookedAt: paneLook?.at, now: now())
        }
        func point(_ xk: String, _ yk: String) -> CGPoint? {
            guard let l = paneLook, let x = number(args[xk]), let y = number(args[yk]) else { return nil }
            return LiveRules.toScreen(x: x, y: y, frameW: l.frameW, frameH: l.frameH, display: l.display)
        }
        func element() -> LiveElement? {
            guard let l = paneLook, let n = number(args["element"]).map({ Int($0) }), n >= 1, n <= l.elements.count else { return nil }
            return l.elements[n - 1]
        }

        var op: LiveOp
        var target: CGPoint?
        var hit: HitInfo?
        var focus: HitInfo?     // typing and keys: the field or control they go to
        var arrival: HitInfo?
        var action: Action
        var keys: String?
        var desc: String
        var bundle: String?
        var typed: String?
        var dropHit: HitInfo?
        var dropPoint: CGPoint?
        var elementRef: AnyObject?
        // Judged by what can be read now, not when the session began: the browser may have come to the front or restarted since.
        live.openPageNames(wait: true)

        switch tool {
        case "click", "drag", "scroll":
            if let problem = checkSeq() { return refuse(problem, "Look at the screen again (mac_look) and use that seq.") }
            guard let p = point("x", "y") else { return refuse("bad_args", "\"x\" and \"y\" must be inside the frame.") }
            target = p
            action = .coordinate
            if tool == "click" {
                let button = MouseButton(rawValue: (args["button"] as? String) ?? "left") ?? .left
                let count = Int(number(args["count"]) ?? 1)
                op = .click(p, button, max(1, min(2, count)))
                desc = (count >= 2 ? "double-click" : (button == .right ? "right-click" : "click"))
            } else if tool == "drag" {
                guard let z = point("x2", "y2") else { return refuse("bad_args", "\"x2\" and \"y2\" must be inside the frame.") }
                op = .drag(p, z)
                dropHit = live.hitTest(z)
                dropPoint = z
                desc = "drag"
            } else {
                op = .scroll(p, Int(number(args["dy"]) ?? 0), Int(number(args["dx"]) ?? 0))
                desc = "scroll"
            }
            if LiveRules.hitsPanel(p, panels: live.ownPanelFrames()) {
                return refuse("would_hit_panel", "That point is on a ShellBot Computer window. Only the person clicks those.")
            }
            hit = live.hitTest(p)
            arrival = hit
            bundle = hit?.bundleID
            desc += " (\(Int(number(args["x"]) ?? 0)), \(Int(number(args["y"]) ?? 0)))"
            if let h = hit, !h.title.isEmpty || !h.role.isEmpty { desc += " \(h.role) \"\(h.names.compactMap { $0 }.joined(separator: " / "))\"" }
        case "type":
            guard let text = args["text"] as? String, !text.isEmpty, text.count <= LiveRules.maxText else {
                return refuse("bad_args", "\"text\" must be 1 to \(LiveRules.maxText) characters.")
            }
            guard LiveRules.typable(text) else {
                return refuse("bad_args", "\"text\" takes visible characters, Tab and line breaks only. Press any other key "
                              + "(Escape, Delete, the arrows, F1 to F12 ...) with mac_key.")
            }
            op = .type(text)
            action = .key
            // A line break types Enter: in a chat that sends.
            keys = LiveRules.typesEnter(text) ? "enter" : nil
            typed = text
            bundle = live.frontApp()?.bundleID
            focus = live.focused()
            // A typed line break or space presses a focused button too.
            if keys != nil || text.contains(" "), let f = focus, LiveRules.pressable.contains(f.role) { hit = f }
            desc = "type \(text.count) characters"
        case "key":
            guard let k = args["keys"] as? String, k.count <= 40, let combo = LiveRules.parseCombo(k) else {
                return refuse("bad_args", "\"keys\" must be one key with optional modifiers, like cmd+t or return.")
            }
            op = .key(combo.0, combo.1)
            action = .key
            keys = k
            bundle = live.frontApp()?.bundleID
            // Enter or Space on a focused button presses it: its title decides, as a click on it would.
            focus = live.focused()
            if LiveRules.keyPresses(k), let f = focus, LiveRules.pressable.contains(f.role) { hit = f }
            desc = "key \(k)"
        case "press", "set_text":
            if let problem = checkSeq() { return refuse(problem, "Look at the screen again (mac_look) and use that seq.") }
            guard let e = element(), let ref = e.ref else { return refuse("bad_args", "\"element\" must be an id from your last look.") }
            elementRef = ref
            target = CGPoint(x: e.frame.midX, y: e.frame.midY)
            bundle = live.bundleID(pid: e.pid)
            if session.background {
                // Only the app this tab read in the background, and never while it is in front: the person is working in it.
                guard let app = liveState.backgroundApp(pane), app.pid == e.pid, LiveRules.inScope(bundleID: bundle, apps: session.apps) else {
                    return refuse("bad_args", "In background mode use an element id from your last mac_look with \"app\".")
                }
                if live.frontApp()?.pid == e.pid { return backgroundStop(pane, refuse) }
            }
            hit = HitInfo(role: e.role, title: e.title, pid: e.pid, bundleID: bundle, subrole: e.subrole)
            if LiveRules.category(bundleID: bundle) == .browser || live.isWebApp(bundle) {
                // A page may have turned the element into something else since it was listed: both names count, no name now is none.
                let e2 = live.reread(e)
                hit = HitInfo(role: e2?.role ?? "", title: e2?.title ?? "", pid: e.pid, bundleID: bundle, subrole: e2?.subrole ?? "")
                if let t = e2?.title, LiveRules.isName(t), t != e.title { hit?.inner = [e.title] }
            }
            // what is at the element's centre, read now: the pointer's arrival there is compared with it (the element's own
            // record above is what the tiers read). In the background something else may cover it: the element is re-read
            // against its own listing instead.
            arrival = session.background ? HitInfo(role: e.role, title: e.title, pid: e.pid, bundleID: bundle, subrole: e.subrole)
                : target.flatMap { live.hitTest($0) }
            action = .element
            if tool == "press" {
                op = .press(ref, e.frame)
                hit?.consent = live.consents(ref)
                desc = "press \(e.role) \"\(e.title)\""
            } else {
                guard let text = args["text"] as? String, text.count <= LiveRules.maxText else {
                    return refuse("bad_args", "\"text\" must be at most \(LiveRules.maxText) characters.")
                }
                op = .setText(ref, text, e.frame)
                focus = hit         // it goes to that field, wherever the caret is
                typed = text
                desc = "set the text of \(e.role) \"\(e.title)\""
            }
        default:  // open
            guard let app = args["app"] as? String, app.range(of: Broker.bundleIDPattern, options: .regularExpression) != nil else {
                return refuse("bad_args", "\"app\" must be a bundle id such as com.apple.TextEdit.")
            }
            op = .open(app)
            action = .element
            bundle = app
            desc = "open \(app)"
        }

        audit = AuditTarget(app: bundle, hit: hit ?? focus)
        if (bundle ?? "").isEmpty {
            return refuse("app_unknown", "Cannot tell which app this step would act on, so it is refused. Look again, or ask the person.")
        }
        if LiveRules.isBlocked(bundleID: bundle) {
            return refuse("blocked_app", blockedAppMessage(bundle))
        }
        // A drag's other end is a step in the app it lands in: the same refusals and questions as where it starts (12/24 review).
        let dropApp = dropHit?.bundleID
        if tool == "drag" {
            if (dropApp ?? "").isEmpty {
                return refuse("app_unknown", "Cannot tell which app the drag would end in, so it is refused. Look again, or ask the person.")
            }
            if LiveRules.isBlocked(bundleID: dropApp) {
                return refuse("blocked_app", blockedAppMessage(dropApp))
            }
        }
        let dropCategory: Category? = tool == "drag" ? LiveRules.category(bundleID: dropApp) : nil
        if tool == "type" || tool == "key" {
            // Keys go to the front app's window: it must be on the screen this tab last looked at. Cannot see it,
            // cannot type into it (12/17: three displays, the picture showed one, the window was on another).
            // No window is refused too: Finder with no window still has the desktop selection (cmd+delete trashes it),
            // and cmd+q quits the app. The menu bar can be clicked instead, where it can be seen.
            guard let l = paneLook else {
                return refuse("not_visible", "Look at the screen first (mac_look): keys go only to a window you have seen.")
            }
            switch live.frontWindowState() {
            case .on(let w) where !l.display.intersects(w):
                return refuse("not_visible", "The front app's window is not on the screen you looked at. Look again; ask the person if it stays.")
            case .noWindow:
                return refuse("not_visible", "The front app has no window on screen, so no keys go to it. Use its menu bar (click what you see), then look again.")
            case .unknown:
                return refuse("not_visible", "Cannot tell where the front app's window is, so nothing was done. Look again; ask the person if it stays.")
            default:
                break
            }
        }
        // In the background the person may go on working: nothing of theirs is moved or typed into.
        if !session.background, LiveRules.personActive(secondsSinceInput: live.secondsSinceInput(), secondsSinceOwnPost: live.secondsSinceOwnPost()) {
            return refuse("person_active", "The person is using the mouse or keyboard. Wait a few seconds, then look again.")
        }
        let category = LiveRules.category(bundleID: bundle)
        if session.freeRun && (category == .finance || dropCategory == .finance) {
            return refuse("blocked_app", "While steps are not asked one by one, finance apps are not touched at all. Stop and tell the person.")
        }
        // A window's close button (maybe unsaved work) and a drop on the Trash ask like a committing step, in every mode.
        var frontRect: CGRect? = nil
        if case .on(let w) = live.frontWindowState() { frontRect = w }
        let closes = (tool == "click" || tool == "press")
            && (hit?.names ?? [nil]).contains {
                LiveRules.clickCloses(hitRole: hit?.role, hitSubrole: hit?.subrole, hitTitle: $0,
                                      point: tool == "click" ? target : nil, frontWindow: frontRect)
            }
        let drops = LiveRules.dropDeletes(title: dropHit?.title)
        // Under the effects' frame or a see-through screen layer, with nothing read underneath: ask (fail closed).
        let unread = hit?.unread == true || dropHit?.unread == true
        // In a web page or a web app: nothing to tell what this step acts on, so no rule about names can catch it. Ask.
        let webApp = live.isWebApp(bundle) || (tool == "drag" && live.isWebApp(dropApp))
        let cannotRead = LiveRules.cannotRead(tool: tool, category: category, webApp: webApp, hit: hit, drop: dropHit,
                                              dropInPage: tool == "drag" && (LiveRules.category(bundleID: dropApp) == .browser || live.isWebApp(dropApp)),
                                              keys: keys, focused: focus)
        // Delete in a mail or chat app's list deletes the mail or the conversation, as cmd+delete does.
        let deletesKey = tool == "key" && LiveRules.deleteKeyInList(category: category, keys: keys, focused: focus)
        // What the text or the key does where it goes: sends in a web page, fills in a password, runs code from the address bar,
        // deletes in a list; or the text is a key or a token, wherever it goes.
        let byInput = deletesKey || LiveRules.enterMaySend(category: category, keys: keys, typed: tool == "type" ? typed : nil, focused: focus)
            || LiveRules.typesPassword(keys: tool == "key" ? keys : nil, typed: typed, focused: focus)
            || LiveRules.runsScriptURL(category: category, keys: keys, typed: typed, focused: focus)
            || LiveRules.looksLikeSecret(typed) || hit?.consent == true
        // "Don't ask each step" was given for the apps the window listed: any other app asks at every step.
        // Both ends of a drag count.
        let outside = session.freeRun && (!LiveRules.inScope(bundleID: bundle, apps: session.apps)
                                          || (tool == "drag" && !LiveRules.inScope(bundleID: dropApp, apps: session.apps)))
        // ... and by the names in a web page only in the browser measured on a real Mac: in any other browser every step asks.
        let browserUnmeasured = session.freeRun && ((category == .browser && !LiveRules.pageNamesMeasured(bundleID: bundle))
                                                    || (dropCategory == .browser && !LiveRules.pageNamesMeasured(bundleID: dropApp)))
        let asCommit = commit || closes || drops || unread || byInput || outside || browserUnmeasured || cannotRead != nil
        // The drop end is judged as a step in its own app (its kind, the name where it lands); the stricter end counts.
        func tierOf(free: Bool) -> Tier {
            let start = LiveRules.tier(action: action, category: category, hit: hit, keys: keys,
                                       commit: asCommit, verified: session.verified, free: free)
            guard let dc = dropCategory else { return start }
            return max(start, LiveRules.tier(action: action, category: dc, hit: dropHit, keys: nil,
                                             commit: asCommit, verified: session.verified, free: free))
        }
        // Every reason of the step. In a free run the step asks exactly when one is there (a reason the set lacks but the
        // tier above still sees asks too: fail closed), and the person's grant may cover some by their kind.
        let grant = session.freeRun ? policy.grant(of: session).flatMap { $0.binding == caller.binding ? $0 : nil } : nil
        var reasons = LiveRules.stepReasons(category: category, hit: hit, keys: keys, dropCategory: dropCategory, dropHit: dropHit,
                                            verified: session.verified)
        let typedByKeys = tool == "type" ? typed : nil
        let facts: [(Bool, AskReason)] = [
            (commit, .aiMarked), (closes, .closeButton), (drops, .trashDrop), (unread, .unread), (cannotRead != nil, .cannotRead),
            (LiveRules.enterMaySend(category: category, keys: keys, typed: typedByKeys, focused: focus), .webSend),
            (LiveRules.typesPassword(keys: tool == "key" ? keys : nil, typed: typed, focused: focus), .password),
            (LiveRules.runsScriptURL(category: category, keys: keys, typed: typed, focused: focus), .scriptURL),
            (LiveRules.looksLikeSecret(typed), .secret), (hit?.consent == true, .consent),
            (outside, .outside), (browserUnmeasured, .browserUnmeasured),
            // Delete in a mail or chat list deletes, as cmd+delete does: only the delete kind covers it
            (deletesKey, .deleteKey),
            // Enter in a page's form field submits it: a "send" while a grant is in play (a plain free run: a later batch)
            (grant != nil && LiveRules.enterSubmits(category: category, keys: keys, typed: typedByKeys, focused: focus), .formEnter),
            // text that goes on after a line break: asked while a grant is in play, never covered
            (grant != nil && GrantRules.textAfterBreak(typedByKeys), .textAfterBreak),
            // Enter (or a typed line break) in a payment or card field pays: it asks in every free run, no grant covers it,
            // and with full trust it waits and is skipped without an answer
            (session.freeRun && (LiveRules.enterSubmits(category: category, keys: keys, typed: typedByKeys, focused: focus)
                || LiveRules.enterInValueBox(category: category, keys: keys, focused: focus))
                && FullTrust.paysField(focus?.names ?? []), .moneyTitle),
        ]
        for (yes, r) in facts where yes { reasons.insert(r) }
        var tier = session.freeRun ? (reasons.isEmpty ? tierOf(free: true) : .L3) : tierOf(free: false)
        let askedWithoutFree = tierOf(free: false) == .L3
        // The grant: every reason a kind the person ticked, and in a browser (either end) a listed site, read now and again
        // just before the step.
        var covered: Set<GrantKind> = []
        let inBrowser = category == .browser || dropCategory == .browser
        func pages() -> [[String]?] {
            var out: [[String]?] = []
            if category == .browser {
                switch tool {
                case "type", "key": out.append(live.pageAddresses(.focus))
                case "press", "set_text": out.append(elementRef.flatMap { live.pageAddresses(.element($0)) })
                default: out.append(target.flatMap { live.pageAddresses(.point($0)) })
                }
            }
            if dropCategory == .browser { out.append(dropPoint.flatMap { live.pageAddresses(.point($0)) }) }
            return out
        }
        var pagesRead: [[String]?] = []
        if tier == .L3, let g = grant, reasons.allSatisfy({ $0.covered(by: g.kinds) }) {
            if inBrowser { pagesRead = pages() }
            let listed = !inBrowser || (!pagesRead.isEmpty && pagesRead.allSatisfy { GrantRules.siteListed($0, sites: g.sites) })
            if GrantRules.lets(reasons, kinds: g.kinds, inBrowser: inBrowser, siteListed: listed) {
                covered = GrantRules.kinds(reasons)
                let start = LiveRules.tier(action: action, category: category, hit: nil, keys: nil, commit: false, verified: true, free: true)
                tier = max(start, dropCategory.map { LiveRules.tier(action: action, category: $0, hit: nil, keys: nil, commit: false,
                                                                     verified: true, free: true) } ?? start)
            }
        }
        // "Hand it all over": what would still ask runs, but for a step that deletes, closes, publishes, grants, makes a key,
        // types a password or that the AI marked (a panel that goes on by itself) and one that pays (a panel, skipped without
        // an answer). Finance apps never get here (refused above).
        var trusted: FullTrust.Outcome? = nil
        if session.freeRun && session.fullTrust && tier == .L3 && covered.isEmpty {
            switch FullTrust.outcome(reasons: reasons, names: (hit?.names ?? [nil]) + (dropHit?.names ?? []), pays: pays) {
            case .runs:
                let start = tierOf(free: true)
                tier = start < .L3 ? start : (action == .coordinate ? .L2F : .L2)
            case let other:
                trusted = other
            }
        }
        let intent = StepNote.intent(args["intent"] as? String, typed: typed)
        let previousTarget = liveState.lastTarget(session.id)
        if let b = bundle { liveState.setLastTarget(session.id, b) }
        if tier < .L3 {
            // the page may have changed since it was read: then nothing is done
            if !covered.isEmpty && inBrowser && pages() != pagesRead {
                return refuse("screen_changed", "The page changed just before the step, so nothing was done. Look again.")
            }
            var context = StepContext(point: session.background ? nil : target, expected: arrival, appPid: hit?.pid, appBundleID: bundle, intent: intent)
            context.background = session.background
            stepStarting(live)
            let before = live.latest()
            if let err = live.perform(op, context: context) {
                var no = refuse(err, "The step could not be done.")
                no.0.result = context.typing.result?.facts
                return no
            }
            var result: [String: Any] = ["done": true, "step": op.kindName]
            if session.freeRun && askedWithoutFree { result["auto"] = true }
            if !covered.isEmpty { result["granted"] = covered.sorted().map { $0.rawValue } }
            // how the text went in (key events, or put in directly past an input method) and whether it arrived: in the reply and the audit log
            for (k, v) in context.typing.result?.facts ?? [:] { result[k] = v }
            if let h = hit { result["hit"] = ["role": h.role, "title": h.title, "app": h.bundleID ?? ""] }
            if case .open(let app) = op {
                // "done" only says the app was opened. Say whether it is in front, so nothing is typed into another app.
                let deadline = now() + openFrontWait
                var front = live.frontApp()?.bundleID ?? ""
                while front.lowercased() != app.lowercased() && now() < deadline {
                    usleep(100_000)
                    front = live.frontApp()?.bundleID ?? ""
                }
                result["front"] = front.lowercased() == app.lowercased()
                result["front_app"] = front
            }
            attachScreenAfter(&result, pane: pane, sessionId: session.id, live: live, spec: AfterSpec(args, listedBefore: !(paneLook?.elements.isEmpty ?? true)), before: before,
                              actionAt: Date().timeIntervalSince1970)
            var reply = Reply(id: id, ok: true, status: "done", result: result, error: nil)
            reply.target = audit
            return (reply, tier, session.id, nil, [])
        }

        // L3: the person decides on the helper's own facts and picture.
        let stepId = LiveState.stepPrefix + String(UUID().uuidString.prefix(12)).lowercased()
        let step = PendingStep(id: stepId, pane: pane, sessionId: session.id, op: op, point: target, hit: hit, arrival: arrival, createdAt: now())
        step.intent = intent
        step.background = session.background
        step.audit = audit
        step.trust = trusted
        step.frontAtAsk = live.frontApp()?.pid
        step.after = AfterSpec(args, listedBefore: !(paneLook?.elements.isEmpty ?? true))
        liveState.add(step)
        var sessionName = ""
        if case .ok(let name, _, _) = tabs.verify(caller, fresh: false) { sessionName = name }
        var model = PanelModel.make(caller: caller, paneFacts: services.paneFacts(for: caller), sessionName: sessionName,
                                    apps: [], reason: "", languages: services.languages(), kind: .action)
        let s = model.strings
        let appName = bundle.flatMap { services.lookupApps(bundleIDs: [$0]).first?.name } ?? (bundle ?? "?")
        var targetText = "\(s.targetLabel): \(appName)" + (bundle.map { " (\($0))" } ?? "")
        var dropsElsewhere = false
        if let d = dropApp, tool == "drag", d.lowercased() != (bundle ?? "").lowercased() {
            let dropName = services.lookupApps(bundleIDs: [d]).first?.name ?? d
            targetText += " → \(dropName) (\(d))"
            dropsElsewhere = true
        }
        var lines = [PanelLine(text: "\(s.actionLabel): \(PanelModel.sanitize(desc, limit: 200))", warn: false),
                     PanelLine(text: targetText, warn: dropsElsewhere)]
        if let text = typed {
            lines.append(PanelLine(text: "\(s.typedLabel): \(PanelModel.sanitize(text, limit: LiveRules.maxText))", warn: true))
        }
        if LiveRules.closesOrDeletes(keys) || deletesKey {
            lines.append(PanelLine(text: s.closeKeyWarn, warn: true))
        }
        if closes {
            lines.append(PanelLine(text: s.closeButtonWarn, warn: true))
        }
        if drops {
            lines.append(PanelLine(text: s.trashDropWarn, warn: true))
        }
        if unread && cannotRead == nil {
            lines.append(PanelLine(text: s.unreadWarn, warn: true))
        }
        if let why = cannotRead {
            let text: String
            switch why {
            case .app: text = s.webAppWarn
            case .focus: text = s.noFocusWarn
            case .key: text = s.pageKeyWarn
            case .name: text = s.noNameWarn
            }
            lines.append(PanelLine(text: text, warn: true))
        }
        if let t = trusted {
            lines.append(PanelLine(text: String(format: t == .money ? s.fullMoneyWaits : s.fullGoesOn, FullTrust.seconds), warn: true))
        } else if session.freeRun {
            lines.append(PanelLine(text: outside ? s.outsideApps : (browserUnmeasured ? s.browserEveryStep : s.freeStillAsks), warn: true))
        }
        // From the third panel of a session on: where "don't ask each step" is. A hint only, no rule changes.
        if LiveRules.showsFreeHint(panelNumber: liveState.countPanel(session.id), freeRun: session.freeRun, verified: session.verified) {
            lines.append(PanelLine(text: s.freeHintText, warn: false, hint: true))
        }
        if LiveRules.menuItemClosesOrDeletes(role: hit?.role, title: hit?.title) {
            lines.append(PanelLine(text: s.closeMenuWarn, warn: true))
        }
        if let prev = previousTarget, let cur = bundle, prev.lowercased() != cur.lowercased() {
            let names = services.lookupApps(bundleIDs: [prev, cur]).map { $0.name ?? $0.bundleID }
            if names.count == 2 {
                lines.append(PanelLine(text: String(format: s.appChangedWarn, names[0], names[1]), warn: true))
            }
        }
        if session.background {
            // which window and, in a browser, which site: page text, one line, cut short, shown here only (never logged)
            let gs = GrantStrings.choose(languages: services.languages())
            if let w = live.windowTitle(elementRef) {
                lines.append(PanelLine(text: String(format: gs.backgroundWindow, PanelModel.sanitize(w, limit: 80)), warn: false))
            }
            if category == .browser {
                let host = (elementRef.flatMap { live.pageAddresses(.element($0)) })?.last.flatMap { URLComponents(string: $0)?.host }
                lines.append(PanelLine(text: host.map { String(format: gs.backgroundSite, PanelModel.sanitize($0, limit: 80)) }
                                       ?? gs.backgroundSiteUnread, warn: host == nil))
            }
            lines.append(PanelLine(text: gs.backgroundNoPicture, warn: true))
        }
        model.actionLines = lines
        if !session.background, let f = live.latest() {
            let around = target.map { CGRect(x: $0.x - 12, y: $0.y - 12, width: 24, height: 24) }
            model.actionImage = live.crop(f, around: around)
        }
        services.presentPanel(panelId: stepId, model: model, onResult: { [weak self] result in
            self?.resolveStep(stepId, result, caller: caller)
        }, onIgnored: { [weak self] why in
            self?.log?.record(caller: caller, tool: "panel", tier: nil, decision: "ignored:" + why,
                              session: session.id, approval: stepId, apps: [], target: audit)
        })
        if trusted != nil { services.closeUnanswered(panelId: stepId, after: TimeInterval(FullTrust.seconds)) }
        // Asked only because what is under the pointer could not be read: say so to the AI and in the audit log
        // (a fixed word), so it can be counted how often the screen-edge rule asks.
        var waiting: [String: Any] = ["approval_id": stepId]
        if let t = trusted { waiting["if_no_answer"] = t == .money ? "skipped" : "goes_on"; waiting["seconds"] = FullTrust.seconds }
        if unread && cannotRead == nil { waiting["unread"] = true }
        if let why = cannotRead { waiting[why == .key ? "page_key" : "no_name"] = true }
        var reply = Reply(id: id, ok: true, status: "waiting_for_person", result: waiting, error: nil)
        reply.target = audit
        return (reply, .L3, session.id, stepId, [])
    }

    /// The person answered a step's panel. Allow runs the step at once, after checking that the target is still the one
    /// the panel showed; the result waits for the AI's `wait`.
    func resolveStep(_ stepId: String, _ result: PanelResult, caller: CallerInfo?) {
        guard let step = liveState.step(stepId), step.state == .pending else { return }
        var result = result
        var auto = false
        if case .unanswered = result {
            // "Hand it all over", nobody answered: a step that goes on goes on; a payment (or anything else) is skipped
            if step.trust == .goesOn {
                log?.record(caller: caller, tool: "panel", tier: "L3", decision: "auto_allowed:no_answer", session: step.sessionId, approval: stepId, apps: [], target: step.audit)
                liveState.update(stepId) { $0.autoAllowed = true }
                result = .allow(foreground: false, live: false)
                auto = true
            } else {
                liveState.update(stepId) { $0.state = .denied; $0.unanswered = true }
                log?.record(caller: caller, tool: "panel", tier: "L3", decision: "skipped:no_answer" + (step.trust == .money ? ":money" : ""),
                            session: step.sessionId, approval: stepId, apps: [], target: step.audit)
                return
            }
        }
        guard case .allow = result else {
            liveState.update(stepId) { $0.state = .denied }
            log?.record(caller: caller, tool: "panel", tier: "L3", decision: "denied", session: step.sessionId, approval: stepId, apps: [], target: step.audit)
            return
        }
        liveState.update(stepId) { $0.state = .running }
        let answered = ProcessInfo.processInfo.systemUptime
        liveState.queue.async { [weak self] in
            guard let self = self else { return }
            var error: String?
            var typed: TypingResult?
            var screen: [String: Any] = [:]
            var found: (at: String, hit: HitInfo?)?        // what was at the target instead, for the log
            if let live = self.live {
                // The answered window fades over the target: look only once it is gone. The comparison stays as strict as it was.
                let windowGone = live.approvalWindowGone()
                let session = self.policy.session(for: step.pane)
                if session?.id != step.sessionId {
                    error = "session_expired"
                } else if step.background && live.frontApp()?.pid == step.hit?.pid {
                    // the person switched to the app while the window was open (it shows no picture): they are in it now
                    error = "background_target_front"
                } else if auto && !step.background && LiveRules.personActive(secondsSinceInput: live.secondsSinceInput(),
                                                                             secondsSinceOwnPost: live.secondsSinceOwnPost()) {
                    // went on by itself: nobody said yes, so the person at the keys now wins, as when it was asked
                    error = "person_active"
                } else if auto && !step.background && step.point == nil && live.frontApp()?.pid != step.frontAtAsk {
                    // a key or text with no point: it goes to the front app, which must still be the one it was asked for
                    error = "screen_changed"
                } else if step.point != nil && !windowGone {
                    error = "screen_changed"
                    found = ("own_window", nil)
                } else if let p = step.point, let before = step.hit, case .click = step.op,
                          let now = live.hitTest(p), now.role != before.role || now.title != before.title || now.bundleID != before.bundleID {
                    error = "screen_changed"
                    found = ("before", now)
                } else {
                    self.stepStarting(live)
                    let before = live.latest()
                    var context = step.context
                    context.answeredAt = answered
                    error = live.perform(step.op, context: context)
                    typed = context.typing.result
                    if error == "screen_changed", let p = step.point { found = ("arrival", live.hitTest(p)) }
                    if error == nil {
                        self.attachScreenAfter(&screen, pane: step.pane, sessionId: step.sessionId, live: live, spec: step.after,
                                               before: before, actionAt: Date().timeIntervalSince1970)
                    }
                }
            } else {
                error = "not_available"
            }
            // logged before the AI's `wait` can see the result, so the audit line never trails what it reports
            self.log?.record(caller: caller, tool: "panel", tier: "L3",
                             decision: (error.map { "approved:failed:" + $0 } ?? "approved:done") + TypingResult.logged(typed?.facts),
                             session: step.sessionId, approval: stepId, apps: [], target: step.audit)
            if let f = found {
                let ms = Int((ProcessInfo.processInfo.systemUptime - answered) * 1000)
                self.log?.record(caller: caller, tool: "panel", tier: nil, decision: "found_instead:\(f.at):\(ms)ms", session: step.sessionId, approval: stepId,
                                 apps: [], target: AuditTarget(app: f.hit?.bundleID, hit: f.hit))
            }
            // ended before the step's result is visible: whoever reads it sees the session gone too (the step is running, so
            // ending the pane does not cancel it)
            if error == "background_target_front", self.endPane(step.pane) { self.noteEnd("background_target_front") }
            self.liveState.update(stepId) { s in
                if let e = error {
                    s.state = .failed
                    s.error = e
                    s.result = typed?.facts ?? [:]
                } else {
                    s.state = .done
                    s.result = ["done": true, "step": s.op.kindName]
                    for (k, v) in typed?.facts ?? [:] { s.result[k] = v }
                    for (k, v) in screen where s.result[k] == nil { s.result[k] = v }
                }
            }
        }
    }

    func waitStep(_ id: Any?, _ caller: CallerInfo, _ stepId: String) -> Out {
        guard let step = liveState.step(stepId) else {
            return (Reply.fail(id, "unknown_approval", "No such approval."), .L0, nil, nil, [])
        }
        guard let pane = caller.pane, step.pane == pane else {
            return (Reply.fail(id, "not_your_approval", "Only the tab that asked can wait on this approval."), .L0, nil, stepId, [])
        }
        let deadline = Date().addingTimeInterval(waitLimit)
        liveState.cond.lock()
        while step.state == .pending || step.state == .running {
            if !liveState.cond.wait(until: deadline) { break }
        }
        let state = step.state
        let res = step.result
        let err = step.error
        liveState.cond.unlock()
        switch state {
        case .pending, .running:
            return (Reply(id: id, ok: true, status: "still_waiting", result: ["approval_id": stepId], error: nil), .L0, step.sessionId, stepId, [])
        case .done:
            var done: [String: Any] = ["approval_id": stepId, "action": res]
            if step.autoAllowed { done["auto"] = "no_answer" }
            return (Reply(id: id, ok: true, status: "approved", result: done, error: nil),
                    .L3, step.sessionId, stepId, [])
        case .denied where step.stopped:
            return (Broker.stoppedReply(id), .L3, step.sessionId, stepId, [])
        case .denied where step.unanswered:
            var no = Reply.fail(id, "skipped_no_answer", "The person did not answer within \(FullTrust.seconds) seconds, so this step (it pays or moves money) was NOT done. Go on with the rest of the job without it; do not try it another way. At the end, tell the person which payment is waiting for them: their phone was told.")
            no.result = ["approval_id": stepId, "money": step.trust == .money]
            return (no, .L3, step.sessionId, stepId, [])
        case .denied:
            return (Reply.fail(id, "denied", "The person denied this step. Stop; do not try another way."), .L3, step.sessionId, stepId, [])
        case .expired where step.cancelled:
            return (Broker.cancelledReply(id), .L3, step.sessionId, stepId, [])
        case .expired:
            return (Reply.fail(id, "expired", "Nobody answered: the time ran out, the session ended, or the screen locked, the Mac slept or ShellBot closed. The step is void."), .L3, step.sessionId, stepId, [])
        case .failed:
            // gone on by itself: nobody allowed it, and the AI must not tell the person they did
            let who = step.autoAllowed ? "Nobody answered within \(FullTrust.seconds) seconds, so it went on by itself" : "The person allowed it"
            var no = Reply.fail(id, err ?? "failed", "\(who), but the step could not be done: \(err ?? "?"). Look again.")
            if !res.isEmpty { no.result = ["approval_id": stepId, "action": res] }
            return (no, .L3, step.sessionId, stepId, [])
        }
    }
}
