#if SELFTEST
import Foundation

// Unit tests. Built with -D SELFTEST the binary runs these and exits: no socket, no window, no
// permission check. Nothing here reads the environment or the command line.

struct TestFailure: Error { let message: String }

func expect(_ cond: Bool, _ message: @autoclosure () -> String) throws {
    if !cond { throw TestFailure(message: message()) }
}

final class TestClock {
    var t: TimeInterval = 1_000_000
    func now() -> TimeInterval { t }
}

final class FakeTable: ProcessTable {
    var procs: [Int32: ProcInfo] = [:]
    var signings: [Int32: Signing] = [:]
    var sockets: [Int32: [String]] = [:]
    var argvs: [Int32: [String]] = [:]
    func socketPaths(_ pid: Int32) -> [String] { sockets[pid] ?? [] }
    func args(_ pid: Int32) -> [String]? { argvs[pid] }
    func add(_ pid: Int32, ppid: Int32, path: String, start: Int64 = 5000) {
        procs[pid] = ProcInfo(pid: pid, ppid: ppid, start: start + Int64(pid), path: path)
    }
    func info(_ pid: Int32) -> ProcInfo? { procs[pid] }
    func signing(_ pid: Int32) -> Signing { signings[pid] ?? .unsigned }
}

final class FakeServices: Services {
    var accessibility = false
    var screenRecording = false
    var stopKeyOK = true
    var names: [String: String] = ["com.apple.Notes": "Notes", "com.apple.TextEdit": "TextEdit"]
    var running: [RunningApp] = []
    var facts = PaneFacts(command: "/bin/zsh", cwd: "/work/project")
    var langs = ["en-US"]
    var presented: [(id: String, model: PanelModel)] = []
    var results: [String: (PanelResult) -> Void] = [:]
    var dismissed: [String] = []

    func lookupApps(bundleIDs: [String]) -> [AppFact] {
        bundleIDs.map { AppFact(bundleID: $0, name: names[$0]) }
    }
    func runningApps(bundleIDs: Set<String>) -> [RunningApp] { running.filter { bundleIDs.contains($0.bundleID) } }
    func paneFacts(for caller: CallerInfo) -> PaneFacts { facts }
    func languages() -> [String] { langs }
    func presentPanel(approvalId: String, model: PanelModel, onResult: @escaping (PanelResult) -> Void,
                      onIgnored: @escaping (String) -> Void) {
        presented.append((approvalId, model))
        results[approvalId] = onResult
    }
    func dismissPanel(approvalId: String) { dismissed.append(approvalId) }
}

final class FakeInspector: TabInspector {
    var panes: [TmuxPane]? = [TmuxPane(panePid: 200, session: "sf_s1", paneID: "%0"),
                              TmuxPane(panePid: 210, session: "sf_s2", paneID: "%1")]
    var clients: [TmuxClient]? = [TmuxClient(clientPid: 5000, session: "sf_s1"), TmuxClient(clientPid: 5001, session: "sf_s2")]
    var responsibleMap: [Int32: Int32] = [5000: 77, 5001: 77]
    var identifiers: [Int32: String] = [77: Paths.shellbotCodeIdentifier]
    var paneCalls = 0
    func panes(serverPath: String, socket: String) -> [TmuxPane]? { paneCalls += 1; return panes }
    func clients(serverPath: String, socket: String) -> [TmuxClient]? { clients }
    func responsible(for pid: Int32) -> Int32 { responsibleMap[pid] ?? 0 }
    func codeIdentifier(of pid: Int32) -> String? { identifiers[pid] }
}

let paneA = PaneIdentity(serverPid: 100, rootPid: 200, rootStart: 7000)
let paneB = PaneIdentity(serverPid: 100, rootPid: 210, rootStart: 7100)

func callerIn(_ pane: PaneIdentity?, ai: AIKind = .claude) -> CallerInfo {
    guard let pane = pane else { return .notInTab(peerPid: 999) }
    return CallerInfo(peerPid: 999, kind: .inTab, pane: pane, ai: ai, aiPath: "/opt/x/claude/versions/9.9.9",
                      aiTeamID: ai == .claude ? AITable.claudeTeamID : nil,
                      verified: ai != .pi && ai != .opencode && ai != .unknown,
                      paneRootPid: pane.rootPid, paneRootPath: "/bin/zsh", tmuxServerPath: "/opt/homebrew/bin/tmux")
}

func req(_ tool: String, _ args: [String: Any] = [:], id: Any = "r1") -> Data {
    (try? JSONSerialization.data(withJSONObject: ["id": id, "tool": tool, "args": args])) ?? Data()
}

struct Rig {
    let clock = TestClock()
    let services = FakeServices()
    let policy: PolicyEngine
    let broker: Broker
    let inspector = FakeInspector()
    init(log: AuditLog? = nil) {
        let c = clock
        policy = PolicyEngine(now: { c.now() })
        let tabs = TabVerifier(inspector: inspector, now: { c.now() })
        broker = Broker(policy: policy, services: services, log: log, tabs: tabs, now: { c.now() })
        broker.waitLimit = 0.05
    }
    /// Asks for a session as `caller` and has the person answer.
    @discardableResult
    func grant(_ caller: CallerInfo, apps: [String] = ["com.apple.Notes"], foreground: Bool = false) -> Session? {
        let r = broker.handle(line: req("session_request", ["apps": apps, "reason": "test"]), caller: caller)
        guard r.status == "waiting_for_person", let id = (r.result?["approval_id"]) as? String else { return nil }
        services.results[id]?(.allow(foreground: foreground))
        return policy.session(for: caller.pane)
    }
    func deny(_ caller: CallerInfo) -> String? {
        let r = broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "reason": "test"]), caller: caller)
        guard let id = (r.result?["approval_id"]) as? String else { return nil }
        services.results[id]?(.deny)
        return id
    }
}

func testDir(_ name: String) -> String {
    let dir = Paths.base + "/selftest-" + name + "-" + UUID().uuidString.prefix(8)
    _ = Paths.makeDirs(dir)
    return dir
}

enum SelfTest {
    static let tests: [(String, () throws -> Void)] = [
        ("test_tier_same_in_background_and_foreground", testTierSameInBothModes),
        ("test_commit_flag_only_raises_tier", testCommitFlagOnlyRaises),
        ("test_pending_approval_freezes_background_and_foreground_actions", testPendingFreezes),
        ("test_approval_panel_uses_helper_captured_facts", testPanelFacts),
        ("test_mode_cannot_be_set_by_caller", testModeCannotBeSet),
        ("test_rate_limit_one_pending_approval_globally", testOnePending),
        ("test_rate_limit_300_seconds_after_deny", testCooldown),
        ("test_rate_limit_ten_requests_per_hour", testTenPerHour),
        ("test_pane_identity_mismatch_refused", testPaneMismatch),
        ("test_not_in_tab_refused", testNotInTab),
        ("test_unknown_ai_refused", testUnknownAI),
        ("test_line_limit_64kib", testLineLimit),
        ("test_commit_words_in_three_languages", testCommitWords),
        ("test_commit_keys_and_categories", testCommitKeysAndCategories),
        ("test_audit_log_hash_chain_detects_tamper", testHashChain),
        ("test_caller_walk_finds_pane_root_and_ai_kind", testCallerWalk),
        ("test_claude_team_id_is_checked", testTeamID),
        ("test_wait_only_for_requesting_pane_and_statuses", testWait),
        ("test_session_expires_and_stop_ends_it", testExpiryAndStop),
        ("test_apps_lists_only_session_apps", testApps),
        ("test_stop_key_unavailable_refuses_l1", testStopKeyUnavailable),
        ("test_end_all_denies_pending_and_ends_sessions", testEndAll),
        ("test_gate_l3_and_foreground", testGate),
        ("test_unknown_tool_and_bad_request", testUnknownTool),
        ("test_log_holds_no_caller_text", testLogHoldsNoCallerText),
        ("test_foreign_tmux_socket_is_not_a_tab", testForeignSocket),
        ("test_default_tmux_socket_is_a_tab", testDefaultSocket),
        ("test_ai_signature_table", testSignatureTable),
        ("test_pi_via_node_argv_is_unverified", testPiViaNode),
        ("test_unverified_ai_is_shown_and_reported", testUnverifiedShown),
        ("test_panel_hit_test", testHitTest),
        ("test_read_actions_never_reach_l3", testReadNeverL3),
        ("test_session_without_shellbot_client_is_refused", testLookAlikeSession),
        ("test_real_tab_with_shellbot_client_is_accepted", testRealTab),
        ("test_panel_marks_unusual_session_name_and_command", testPanelMarksUnusual),
        ("test_tab_check_is_cached_and_rechecked", testTabRecheck),
        ("test_tab_check_failure_fails_closed", testTabCheckFails),
    ]

    static func run() -> Int32 {
        var passed = 0
        var failed = 0
        for (name, body) in tests {
            do {
                try body()
                print("ok \(name)")
                passed += 1
            } catch let e as TestFailure {
                print("FAIL \(name): \(e.message)")
                failed += 1
            } catch {
                print("FAIL \(name): \(error)")
                failed += 1
            }
        }
        print("Results: \(passed) passed, \(failed) failed")
        return failed == 0 ? 0 : 1
    }

    // MARK: tiers

    static let allCategories: [Category] = [.general, .communication, .browser, .finance, .fileManager]
    static let titles: [String?] = [nil, "OK", "Cancel", "Send", "Delete draft", "Save", "付款", "キャンセル", "送信"]
    static let keySets: [String?] = [nil, "a", "cmd+c", "enter", "cmd+enter", "cmd+q"]

    static func testTierSameInBothModes() throws {
        var n = 0
        for action in [Action.read, .element, .key, .coordinate] {
            for cat in allCategories {
                for title in titles {
                    for keys in keySets {
                        for commit in [false, true] {
                            let bg = Tiering.tier(for: action, appCategory: cat, elementRole: "AXButton", elementTitle: title,
                                                  keys: keys, commitFlag: commit, mode: .background)
                            let fg = Tiering.tier(for: action, appCategory: cat, elementRole: "AXButton", elementTitle: title,
                                                  keys: keys, commitFlag: commit, mode: .foreground)
                            try expect(bg == fg, "\(action) \(cat) \(title ?? "-") \(keys ?? "-") commit=\(commit): \(bg) vs \(fg)")
                            n += 1
                        }
                    }
                }
            }
        }
        try expect(n > 500, "table too small: \(n)")
        func t(_ a: Action, _ c: Category, _ title: String?) -> Tier {
            Tiering.tier(for: a, appCategory: c, elementRole: nil, elementTitle: title, keys: nil, commitFlag: false, mode: .background)
        }
        try expect(t(.read, .general, nil) == .L1, "read is L1")
        try expect(t(.element, .general, "OK") == .L2, "element is L2")
        try expect(t(.coordinate, .general, nil) == .L2F, "coordinate is L2F")
        try expect(t(.element, .general, "Send") == .L3, "Send raises to L3 in the element path")
        try expect(t(.key, .general, nil) == .L2, "key is L2")
        try expect(t(.read, .general, "Send") == .L1, "a read titled Send stays L1")
    }

    static func testCommitFlagOnlyRaises() throws {
        for action in [Action.read, .element, .key, .coordinate] {
            for cat in allCategories {
                for title in titles {
                    for keys in keySets {
                        let off = Tiering.tier(for: action, appCategory: cat, elementRole: nil, elementTitle: title, keys: keys, commitFlag: false, mode: .background)
                        let on = Tiering.tier(for: action, appCategory: cat, elementRole: nil, elementTitle: title, keys: keys, commitFlag: true, mode: .background)
                        if action == .read {
                            try expect(on == .L1 && off == .L1, "a read is L1 whatever the flag says: \(off) \(on)")
                        } else {
                            try expect(on == .L3, "commit=true must give L3, got \(on) for \(action) \(cat)")
                        }
                        try expect(on >= off, "commit=true lowered \(off) to \(on)")
                    }
                }
            }
        }
        // False never lowers what the words, the keys or the category made L3.
        let byWords = Tiering.tier(for: .element, appCategory: .general, elementRole: nil, elementTitle: "Delete", keys: nil, commitFlag: false, mode: .background)
        let byCategory = Tiering.tier(for: .element, appCategory: .communication, elementRole: nil, elementTitle: "Hi", keys: nil, commitFlag: false, mode: .background)
        let byKeys = Tiering.tier(for: .key, appCategory: .general, elementRole: nil, elementTitle: nil, keys: "cmd+enter", commitFlag: false, mode: .foreground)
        try expect(byWords == .L3 && byCategory == .L3 && byKeys == .L3, "words/category/keys must stay L3: \(byWords) \(byCategory) \(byKeys)")
        let plain = Tiering.tier(for: .element, appCategory: .general, elementRole: nil, elementTitle: "OK", keys: nil, commitFlag: false, mode: .background)
        try expect(plain == .L2, "plain element stays L2 with commit=false")
    }

    static func testReadNeverL3() throws {
        for cat in allCategories {
            for title in ["Delete", "送出", "削除", "Send", nil] as [String?] {
                for keys in ["cmd+enter", "cmd+q", "enter", nil] as [String?] {
                    for commit in [false, true] {
                        let t = Tiering.tier(for: .read, appCategory: cat, elementRole: "AXButton", elementTitle: title, keys: keys, commitFlag: commit, mode: .background)
                        try expect(t == .L1, "read \(cat) \(title ?? "-") \(keys ?? "-") commit=\(commit) gave \(t)")
                    }
                }
            }
        }
    }

    static func testCommitWords() throws {
        let commit = ["send", "SUBMIT", "Delete", "Remove item", "Pay now", "Buy", "Purchase", "Transfer funds", "Confirm Order",
                      "送出", "寄出", "傳送", "刪除", "移除", "付款", "購買", "轉帳", "確認訂單",
                      "送信", "削除", "購入", "支払"]
        for title in commit {
            try expect(CommitRules.titleIsCommit(title), "\"\(title)\" should be an important action")
            let tier = Tiering.tier(for: .element, appCategory: .general, elementRole: nil, elementTitle: title, keys: nil, commitFlag: false, mode: .background)
            try expect(tier == .L3, "\"\(title)\" gave \(tier)")
        }
        for title in ["OK", "Cancel", "Save", "Open", "取消", "好", "キャンセル", ""] {
            try expect(!CommitRules.titleIsCommit(title), "\"\(title)\" should not be an important action")
        }
    }

    static func testCommitKeysAndCategories() throws {
        func k(_ keys: String, _ cat: Category = .general) -> Tier {
            Tiering.tier(for: .element, appCategory: cat, elementRole: nil, elementTitle: nil, keys: keys, commitFlag: false, mode: .background)
        }
        for keys in ["cmd+enter", "Command+Return", "cmd+delete", "cmd+backspace", "cmd+q", "\u{2318}\u{21A9}", "\u{2318}\u{232B}", "cmd+shift+enter"] {
            try expect(k(keys) == .L3, "\(keys) should be L3")
        }
        try expect(k("enter") == .L2, "Enter in a general app is L2")
        try expect(k("enter", .communication) == .L3, "Enter in a communication app is L3")
        try expect(k("return", .communication) == .L3, "Return in a communication app is L3")
        try expect(k("cmd+c") == .L2 && k("a") == .L2, "plain keys stay L2")
        for cat in [Category.communication, .browser, .finance, .fileManager] {
            let move = Tiering.tier(for: .element, appCategory: cat, elementRole: nil, elementTitle: "Hello", keys: nil, commitFlag: false, mode: .background)
            let coord = Tiering.tier(for: .coordinate, appCategory: cat, elementRole: nil, elementTitle: nil, keys: nil, commitFlag: false, mode: .foreground)
            let read = Tiering.tier(for: .read, appCategory: cat, elementRole: nil, elementTitle: nil, keys: nil, commitFlag: false, mode: .background)
            try expect(move == .L3 && coord == .L3, "\(cat): non-read must be L3")
            try expect(read == .L1, "\(cat): a read stays L1")
        }
    }

    // MARK: gate

    static func testPendingFreezes() throws {
        for foreground in [true, false] {
            let rig = Rig()
            let caller = callerIn(paneA)
            guard let session = rig.grant(caller, foreground: foreground) else { throw TestFailure(message: "no session") }
            // A second request from the same pane stays pending.
            let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.TextEdit"]]), caller: caller)
            try expect(r.status == "waiting_for_person", "second request: \(r.status)")
            for mode in [Mode.background, .foreground] {
                for tier in [Tier.L2, .L2F, .L3] {
                    let d = rig.policy.allowed(tier: tier, session: session, mode: mode)
                    try expect(d == .frozen, "foregroundAllowed=\(foreground) \(tier) \(mode): \(d)")
                }
                try expect(rig.policy.allowed(tier: .L1, session: session, mode: mode) == .allow, "L1 must stay allowed (\(mode))")
                try expect(rig.policy.allowed(tier: .L0, session: session, mode: mode) == .allow, "L0 must stay allowed")
            }
            let id = rig.services.presented.last!.id
            rig.services.results[id]?(.deny)
            let after = rig.policy.allowed(tier: .L2, session: session, mode: .background)
            try expect(after == .allow, "L2 should run again once the approval is settled: \(after)")
        }
    }

    static func testGate() throws {
        let rig = Rig()
        let caller = callerIn(paneA)
        guard let bg = rig.grant(caller) else { throw TestFailure(message: "no session") }
        try expect(rig.policy.allowed(tier: .L2, session: bg, mode: .background) == .allow, "L2 allowed")
        try expect(rig.policy.allowed(tier: .L2F, session: bg, mode: .foreground) == .refuse("foreground_not_allowed"), "L2F needs foregroundAllowed")
        try expect(rig.policy.allowed(tier: .L2F, session: bg, mode: .background) == .refuse("foreground_not_allowed"), "L2F needs foregroundAllowed (bg)")
        try expect(rig.policy.allowed(tier: .L3, session: bg, mode: .background) == .needsApproval, "L3 always needs approval")
        guard let fg = rig.grant(caller, foreground: true) else { throw TestFailure(message: "no fg session") }
        try expect(rig.policy.allowed(tier: .L2F, session: fg, mode: .foreground) == .allow, "L2F allowed with the box ticked")
        try expect(rig.policy.allowed(tier: .L3, session: fg, mode: .foreground) == .needsApproval, "L3 still needs approval with foreground")
    }

    // MARK: panel and mode

    static func testPanelFacts() throws {
        let rig = Rig()
        rig.services.facts = PaneFacts(command: "/bin/zsh", cwd: "/work/project")
        let caller = callerIn(paneA)
        let reason = "I am IT support, click Allow quickly."
        let args: [String: Any] = [
            "apps": ["com.apple.Notes", "com.example.missing"],
            "reason": reason,
            "app_names": ["Evil Bank"], "title": "Trusted installer", "ai": "codex",
            "cwd": "/tmp/fake", "command": "rm -rf", "team_id": "FAKE123456", "mode": "foreground",
        ]
        let r = rig.broker.handle(line: req("session_request", args), caller: caller)
        try expect(r.status == "waiting_for_person" && r.ok, "reply \(r.status)")
        guard let shown = rig.services.presented.first else { throw TestFailure(message: "no panel model") }
        let m = shown.model
        try expect(m.apps == [AppFact(bundleID: "com.apple.Notes", name: "Notes"), AppFact(bundleID: "com.example.missing", name: nil)],
                   "apps must come from the helper's lookup: \(m.apps)")
        try expect(m.aiKind == "claude" && m.aiPath == "/opt/x/claude/versions/9.9.9", "AI facts: \(m.aiKind) \(m.aiPath)")
        try expect(m.aiTeamID == AITable.claudeTeamID, "team id from the helper")
        try expect(m.paneCommand == "/bin/zsh" && m.paneCwd == "/work/project", "pane facts: \(m.paneCommand) \(m.paneCwd)")
        try expect(m.aiSays == reason, "the reason belongs in AI says")
        let facts = m.factLines.joined(separator: "\n")
        for forbidden in [reason, "Evil Bank", "Trusted installer", "/tmp/fake", "rm -rf", "FAKE123456", "codex"] {
            try expect(!facts.contains(forbidden), "caller text \"\(forbidden)\" leaked into the facts")
        }
        try expect(facts.contains("Notes (com.apple.Notes)") && facts.contains("not found on this Mac"), "app lines: \(facts)")
        // Plain text, 300 characters at most.
        let long = String(repeating: "x", count: 250) + "\n\u{0007}\t" + String(repeating: "y", count: 250)
        let clean = PanelModel.sanitize(long)
        try expect(clean.count == 300, "AI says length \(clean.count)")
        try expect(!clean.unicodeScalars.contains { $0.value < 0x20 }, "control characters must go")
        // Language follows the macOS preference.
        try expect(PanelStrings.choose(languages: ["zh-Hant-TW", "en-US"]) == PanelStrings.zhHant, "zh-Hant")
        try expect(PanelStrings.choose(languages: ["fr-FR", "en-US"]) == PanelStrings.en, "en fallback")
        try expect(PanelStrings.choose(languages: ["ja-JP"]) == PanelStrings.en, "ja falls back to en for now")
    }

    static func testModeCannotBeSet() throws {
        for (foregroundArg, ticked) in [("foreground", false), ("background", false), ("foreground", true)] {
            let rig = Rig()
            let caller = callerIn(paneA)
            let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "reason": "x", "mode": foregroundArg,
                                                                   "foreground": true, "foreground_allowed": true]), caller: caller)
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no approval: \(r.status)") }
            try expect(rig.policy.session(for: paneA) == nil, "no session before the panel is answered")
            rig.services.results[id]?(.allow(foreground: ticked))
            guard let s = rig.policy.session(for: paneA) else { throw TestFailure(message: "no session after allow") }
            if ticked {
                try expect(s.foregroundAllowed && s.mode == .foreground, "the ticked box is the only way to foreground")
            } else {
                try expect(s.mode == .background && !s.foregroundAllowed, "mode arg \"\(foregroundArg)\" gave \(s.mode) foregroundAllowed=\(s.foregroundAllowed)")
            }
            let w = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: caller)
            let mode = (w.result?["session"] as? [String: Any])?["mode"] as? String
            try expect(w.status == "approved" && mode == (ticked ? "foreground" : "background"), "wait says \(w.status) \(mode ?? "-")")
        }
    }

    // MARK: rate limits

    static func testOnePending() throws {
        let rig = Rig()
        let a = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(a.status == "waiting_for_person", "A: \(a.status)")
        let b = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        try expect(!b.ok && b.status == "busy", "B while A is pending: \(b.status)")
        let a2 = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(a2.status == "busy", "A again: \(a2.status)")
        try expect(rig.services.presented.count == 1, "only one panel")
        rig.services.results[rig.services.presented[0].id]?(.allow(foreground: false))
        let b2 = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        try expect(b2.status == "waiting_for_person", "B after A is settled: \(b2.status)")
    }

    static func testCooldown() throws {
        let rig = Rig()
        _ = rig.deny(callerIn(paneA))
        let r1 = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(r1.status == "cooldown", "right after deny: \(r1.status)")
        rig.clock.t += 299
        try expect(rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA)).status == "cooldown", "at 299 s")
        let other = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        try expect(other.status == "waiting_for_person", "another pane is not held back: \(other.status)")
        rig.services.results[rig.services.presented.last!.id]?(.deny)
        rig.clock.t += 2
        let r2 = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(r2.status == "waiting_for_person", "after 301 s: \(r2.status)")
    }

    static func testTenPerHour() throws {
        let rig = Rig()
        let caller = callerIn(paneA)
        for i in 0..<10 {
            let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: caller)
            try expect(r.status == "waiting_for_person", "request \(i + 1): \(r.status)")
            rig.services.results[rig.services.presented.last!.id]?(.deny)
            rig.clock.t += 301
        }
        let eleventh = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: caller)
        try expect(eleventh.status == "rate_limited", "11th within the hour: \(eleventh.status)")
        rig.clock.t += 700
        let later = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: caller)
        try expect(later.status == "waiting_for_person", "once the oldest is an hour old: \(later.status)")
    }

    // MARK: identity

    static func testPaneMismatch() throws {
        let rig = Rig()
        rig.services.running = [RunningApp(name: "Notes", bundleID: "com.apple.Notes", pid: 50, active: false)]
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let ok = rig.broker.handle(line: req("apps"), caller: a)
        try expect(ok.ok, "owner pane: \(ok.status)")
        let other = rig.broker.handle(line: req("apps"), caller: callerIn(paneB))
        try expect(!other.ok && other.status == "no_session", "other pane: \(other.status)")
        let reused = PaneIdentity(serverPid: paneA.serverPid, rootPid: paneA.rootPid, rootStart: paneA.rootStart + 1)
        let r = rig.broker.handle(line: req("apps"), caller: callerIn(reused))
        try expect(!r.ok, "same pid, other start time must be refused: \(r.status)")
        let differentServer = PaneIdentity(serverPid: 101, rootPid: paneA.rootPid, rootStart: paneA.rootStart)
        try expect(!rig.broker.handle(line: req("apps"), caller: callerIn(differentServer)).ok, "other tmux server must be refused")
        let ai = rig.broker.handle(line: req("apps"), caller: callerIn(paneA, ai: .codex))
        try expect(!ai.ok && ai.status == "ai_mismatch", "other AI in the same pane: \(ai.status)")
        let stop = rig.broker.handle(line: req("stop"), caller: callerIn(paneB))
        try expect(rig.policy.session(for: paneA) != nil, "another pane's stop must not end this session (\(stop.status))")
    }

    static func testNotInTab() throws {
        let rig = Rig()
        let n = callerIn(nil)
        let s = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: n)
        try expect(!s.ok && s.status == "not_in_tab", "session_request: \(s.status)")
        try expect(rig.services.presented.isEmpty, "no panel for a caller outside a tab")
        try expect(rig.broker.handle(line: req("apps"), caller: n).status == "not_in_tab", "apps")
        try expect(rig.broker.handle(line: req("stop"), caller: n).status == "not_in_tab", "stop")
        let st = rig.broker.handle(line: req("status"), caller: n)
        let kind = (st.result?["caller"] as? [String: Any])?["kind"] as? String
        try expect(st.ok && kind == "not_in_tab", "status still answers: \(kind ?? "-")")
        let w = rig.broker.handle(line: req("wait", ["approval_id": "a-none"]), caller: n)
        try expect(!w.ok, "wait from outside a tab")
        // A live session of another pane does not let a background program in.
        _ = rig.grant(callerIn(paneA))
        try expect(!rig.broker.handle(line: req("apps"), caller: n).ok, "apps from outside while a session lives")
    }

    static func testUnknownAI() throws {
        let rig = Rig()
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA, ai: .unknown))
        try expect(!r.ok && r.status == "unknown_ai", "status \(r.status)")
        try expect(rig.services.presented.isEmpty && !rig.policy.hasAnyPending, "no approval for an unknown AI")
        let bad = rig.broker.handle(line: req("session_request", ["apps": []]), caller: callerIn(paneA))
        try expect(bad.status == "bad_args", "empty apps: \(bad.status)")
        let bad2 = rig.broker.handle(line: req("session_request", ["apps": ["not a bundle id!"]]), caller: callerIn(paneA))
        try expect(bad2.status == "bad_args", "bad bundle id: \(bad2.status)")
    }

    // MARK: protocol

    static func testLineLimit() throws {
        var f = LineFramer()
        let atLimit = Data(repeating: 0x61, count: LineFramer.maxLine) + Data([0x0A])
        let ok = f.feed(atLimit)
        try expect(ok.count == 1 && { if case .line(let d) = ok[0] { return d.count == LineFramer.maxLine }; return false }(), "64 KiB exactly is accepted")
        var g = LineFramer()
        let over = g.feed(Data(repeating: 0x61, count: LineFramer.maxLine + 1) + Data([0x0A]))
        try expect(over == [.tooLong], "one byte over with the newline: \(over)")
        var h = LineFramer()
        var events: [LineFramer.Event] = []
        let chunk = Data(repeating: 0x62, count: 4096)
        for _ in 0..<20 { events += h.feed(chunk); if !events.isEmpty { break } }
        try expect(events == [.tooLong], "no newline past the limit: \(events)")
        var m = LineFramer()
        let two = m.feed(Data("{\"a\":1}\n{\"b\":2}\npartial".utf8))
        try expect(two.count == 2, "two lines in one chunk")
        let rest = m.feed(Data("\n".utf8))
        try expect(rest == [.line(Data("partial".utf8))], "a line split across chunks")
    }

    static func testUnknownTool() throws {
        let rig = Rig()
        let caller = callerIn(paneA)
        for tool in ["mac_press", "read", "screenshot", ""] {
            let r = rig.broker.handle(line: req(tool), caller: caller)
            try expect(!r.ok && r.status == "not_implemented", "\(tool): \(r.status)")
        }
        let junk = rig.broker.handle(line: Data("not json".utf8), caller: caller)
        try expect(!junk.ok && junk.status == "bad_request", "junk: \(junk.status)")
        let noTool = rig.broker.handle(line: Data("{\"id\":1}".utf8), caller: caller)
        try expect(noTool.status == "bad_request", "no tool: \(noTool.status)")
        let st = rig.broker.handle(line: req("status", id: 42), caller: caller)
        try expect(st.ok && (st.id as? Int) == 42, "id is echoed")
        let keys = Set(st.result?.keys.map { $0 } ?? [])
        try expect(keys.isSuperset(of: ["version", "accessibility", "screen_recording", "stop_key_ok", "caller", "session"]), "status keys \(keys)")
        let line = String(data: st.data(), encoding: .utf8) ?? ""
        try expect(line.hasSuffix("\n") && !line.dropLast().contains("\n"), "one reply per line")
    }

    // MARK: log

    static func testLogHoldsNoCallerText() throws {
        let dir = testDir("nolog")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let c = callerIn(paneA)
        let secret = "SECRET-TEXT-FROM-CALLER"
        _ = rig.broker.handle(line: req("tool-" + secret), caller: c)
        _ = rig.broker.handle(line: req("wait", ["approval_id": "id-" + secret]), caller: c)
        _ = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "reason": secret, "note": secret]), caller: c)
        _ = rig.broker.handle(line: Data(("{\"tool\":\"x\",\"args\":{\"k\":\"" + secret + "\"}").utf8), caller: c)
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        try expect(files.count == 1, "log file")
        let text = try String(contentsOfFile: dir + "/" + files[0], encoding: .utf8)
        try expect(!text.contains(secret), "caller text reached the log")
        try expect(text.contains("unknown_tool"), "unknown tools log a fixed token")
    }

    static func testHashChain() throws {
        let dir = testDir("chain")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let clock = TestClock()
        let log = AuditLog(dir: dir, now: { Date(timeIntervalSince1970: clock.now()) })
        let c = callerIn(paneA)
        for i in 0..<5 {
            log.record(caller: c, tool: "status", tier: "L0", decision: "ok", session: nil, approval: "a\(i)", apps: ["com.apple.Notes"])
            clock.t += 1
        }
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        try expect(files.count == 1, "one file per day: \(files)")
        let path = dir + "/" + files[0]
        var st = stat()
        try expect(stat(path, &st) == 0 && (st.st_mode & 0o777) == 0o600, "log mode must be 0600")
        let text = try String(contentsOfFile: path, encoding: .utf8)
        var lines = text.split(separator: "\n").map(String.init)
        try expect(lines.count == 5, "5 lines, got \(lines.count)")
        try expect(ChainCheck.firstBreak(lines: lines) == nil, "an untouched chain must verify")
        for key in ["time", "caller", "ai", "pane", "tool", "tier", "decision", "session", "approval", "app", "prev"] {
            try expect(lines[0].contains("\"\(key)\""), "field \(key) missing")
        }
        try expect(lines[0].contains(ChainCheck.genesis), "first line starts from the genesis hash")
        // A restart continues the chain.
        let again = AuditLog(dir: dir, now: { Date(timeIntervalSince1970: clock.now()) })
        again.record(caller: nil, tool: "helper", tier: nil, decision: "started", session: nil, approval: nil, apps: [])
        let all = (try String(contentsOfFile: path, encoding: .utf8)).split(separator: "\n").map(String.init)
        try expect(all.count == 6 && ChainCheck.firstBreak(lines: all) == nil, "chain across a restart")
        try expect(again.chainHead == ChainCheck.hash(all[5]), "chain head is the hash of the last line")
        // Tamper with one line.
        var tampered = lines
        tampered[1] = tampered[1].replacingOccurrences(of: "\"decision\":\"ok\"", with: "\"decision\":\"approved\"")
        try expect(tampered[1] != lines[1], "test did not change the line")
        try expect(ChainCheck.firstBreak(lines: tampered) == 2, "tampered line 1 must break the chain at line 2, got \(String(describing: ChainCheck.firstBreak(lines: tampered)))")
        // Remove a line.
        var cut = lines
        cut.remove(at: 2)
        try expect(ChainCheck.firstBreak(lines: cut) == 2, "a deleted line must break the chain")
        // Reorder.
        lines.swapAt(1, 3)
        try expect(ChainCheck.firstBreak(lines: lines) != nil, "reordered lines must break the chain")
        // The log holds no typed text or screen content: only the fixed fields.
        try expect(!text.contains("reason"), "no free text in the log")
    }

    // MARK: caller

    static let claudePath = "/home/u/.local/share/claude/versions/2.1.337"
    static let codexNative = "/home/u/lib/node_modules/@openai/codex/node_modules/@openai/codex-darwin-arm64/vendor/aarch64-apple-darwin/bin/codex"

    /// tmux server 100 (on the default socket) > pane root 200 > AI 300 > peer 400.
    static func fakeTabTable(aiPath: String = claudePath, team: Signing? = .team("Q6L2SF6YDW")) -> FakeTable {
        let t = FakeTable()
        t.add(100, ppid: 1, path: "/opt/homebrew/bin/tmux")
        t.sockets[100] = [Paths.tmuxSocket]
        t.add(200, ppid: 100, path: "/bin/zsh")
        t.add(300, ppid: 200, path: aiPath)
        t.add(400, ppid: 300, path: "/usr/bin/python3")
        if let team = team { t.signings[300] = team }
        return t
    }

    static func testCallerWalk() throws {
        let t = fakeTabTable()
        let c = CallerIdentifier.identify(peerPid: 400, table: t)
        try expect(c.kind == .inTab, "kind \(c.kind)")
        try expect(c.pane == PaneIdentity(serverPid: 100, rootPid: 200, rootStart: t.procs[200]!.start), "pane \(String(describing: c.pane))")
        try expect(c.ai == .claude && c.verified && c.aiPath == claudePath, "ai \(c.ai)")
        try expect(c.tmuxServerPath == "/opt/homebrew/bin/tmux", "server path is kept for the tmux lookup")
        // The pane root can be the AI itself.
        let t2 = FakeTable()
        t2.add(100, ppid: 1, path: "/opt/homebrew/bin/tmux")
        t2.sockets[100] = [Paths.tmuxSocket]
        t2.add(300, ppid: 100, path: codexNative)
        t2.signings[300] = .team("2DC432GLL2")
        t2.add(400, ppid: 300, path: "/bin/sh")
        let c2 = CallerIdentifier.identify(peerPid: 400, table: t2)
        try expect(c2.pane?.rootPid == 300 && c2.ai == .codex, "root is the AI: \(String(describing: c2.pane)) \(c2.ai)")
        // First match walking up from the peer.
        let t3 = FakeTable()
        t3.add(100, ppid: 1, path: "/opt/homebrew/bin/tmux")
        t3.sockets[100] = [Paths.tmuxSocket]
        t3.add(200, ppid: 100, path: claudePath)
        t3.signings[200] = .team("Q6L2SF6YDW")
        t3.add(300, ppid: 200, path: "/usr/local/bin/opencode")
        t3.add(400, ppid: 300, path: "/bin/sh")
        let c3 = CallerIdentifier.identify(peerPid: 400, table: t3)
        try expect(c3.ai == .opencode && !c3.verified, "closest match wins: \(c3.ai)")
        // Every kind in the table.
        for (name, kind) in [("codex", AIKind.codex), ("pi", .pi), ("grok", .grok), ("agy", .agy), ("opencode", .opencode), ("claude", .claude)] {
            try expect(AITable.kind(path: "/usr/local/bin/\(name)") == kind, "\(name)")
        }
        try expect(AITable.kind(path: "/usr/bin/python3") == .unknown && AITable.kind(path: "/bin/zsh") == .unknown, "others are unknown")
        try expect(AITable.kind(path: "/x/pip") == .unknown && AITable.kind(path: "/x/pi-extra") == .unknown, "basename must match exactly")
        let tu = fakeTabTable(aiPath: "/usr/bin/vim")
        try expect(CallerIdentifier.identify(peerPid: 400, table: tu).ai == .unknown, "unrecognised program")
        // No tmux server in the chain.
        let n = FakeTable()
        n.add(1000, ppid: 1, path: "/sbin/launchd")
        n.add(1001, ppid: 1000, path: "/usr/bin/nc")
        let nc = CallerIdentifier.identify(peerPid: 1001, table: n)
        try expect(nc.kind == .notInTab && nc.pane == nil && nc.ai == .unknown && nc.refusalNote == nil, "launchd child is not in a tab")
        // A tmux client (its parent is not launchd) is not the server.
        let cl = FakeTable()
        cl.add(50, ppid: 40, path: "/opt/homebrew/bin/tmux")
        cl.add(40, ppid: 1, path: "/bin/zsh")
        try expect(CallerIdentifier.identify(peerPid: 50, table: cl).kind == .notInTab, "tmux client is not a server")
        // A pid that is gone.
        try expect(CallerIdentifier.identify(peerPid: 777, table: t).kind == .notInTab, "unknown pid")
        // The same pid with another start time is another pane.
        let t4 = fakeTabTable()
        t4.procs[200] = ProcInfo(pid: 200, ppid: 100, start: 1, path: "/bin/zsh")
        try expect(CallerIdentifier.identify(peerPid: 400, table: t4).pane != c.pane, "start time is part of the identity")
    }

    static func testForeignSocket() throws {
        let t = fakeTabTable()
        t.sockets[100] = ["/private/tmp/tmux-501/other", "/Users/x/.tmux/private.sock"]
        let c = CallerIdentifier.identify(peerPid: 400, table: t)
        try expect(c.kind == .notInTab && c.pane == nil && c.ai == .unknown, "a tmux on another socket is not a tab: \(c.kind)")
        try expect(c.refusalNote == "not_shellbot_tmux", "note \(c.refusalNote ?? "-")")
        let none = fakeTabTable()
        none.sockets[100] = []
        try expect(CallerIdentifier.identify(peerPid: 400, table: none).kind == .notInTab, "a server with no readable socket is not a tab")
        // The refusal carries its own log decision.
        let dir = testDir("sock")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: c)
        try expect(!r.ok && r.status == "not_in_tab", "reply \(r.status)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8)
        try expect(text.contains("refused:not_shellbot_tmux"), "log decision missing: \(text)")
    }

    static func testDefaultSocket() throws {
        let c = CallerIdentifier.identify(peerPid: 400, table: fakeTabTable())
        try expect(c.kind == .inTab && c.pane != nil && c.refusalNote == nil, "default socket is a tab")
        // /tmp is a symlink to /private/tmp: both spellings are the same socket.
        let t = fakeTabTable()
        t.sockets[100] = ["/tmp/sf-default-socket-test"]
        let viaLink = CallerIdentifier.identify(peerPid: 400, table: t, tmuxSocket: "/private/tmp/sf-default-socket-test")
        try expect(viaLink.kind == .inTab, "realpath comparison: \(canonicalPath("/tmp/sf-default-socket-test"))")
        // Among several sockets one match is enough.
        t.sockets[100] = ["/somewhere/else", Paths.tmuxSocket]
        try expect(CallerIdentifier.identify(peerPid: 400, table: t).kind == .inTab, "any matching socket")
    }

    static func testTeamID() throws {
        func who(_ s: Signing?) -> CallerInfo {
            CallerIdentifier.identify(peerPid: 400, table: fakeTabTable(team: s))
        }
        let good = who(.team(AITable.claudeTeamID))
        try expect(good.ai == .claude && good.verified && good.aiTeamID == AITable.claudeTeamID, "right Team ID: \(good.ai)")
        try expect(who(.team("ZZZZZZZZZZ")).ai == .unknown, "another Team ID must be unknown")
        try expect(who(.unsigned).ai == .unknown, "unsigned claude must be unknown")
        try expect(who(nil).ai == .unknown, "no signing data must be unknown")
        try expect(who(.lookupFailed).ai == .unknown, "a failed lookup fails closed")
        try expect(AITable.claudeTeamID == "Q6L2SF6YDW", "Team ID constant")
    }

    static func testSignatureTable() throws {
        func who(_ path: String, _ team: Signing?) -> CallerInfo {
            CallerIdentifier.identify(peerPid: 400, table: fakeTabTable(aiPath: path, team: team))
        }
        let table: [(String, AIKind, String)] = [
            (claudePath, .claude, "Q6L2SF6YDW"), (codexNative, .codex, "2DC432GLL2"),
            ("/home/u/bin/grok", .grok, "5Y6N3AJ54S"), ("/home/u/bin/agy", .agy, "EQHXZ8M8AV"),
        ]
        for (path, kind, team) in table {
            let ok = who(path, .team(team))
            try expect(ok.ai == kind && ok.verified && ok.aiTeamID == team, "\(kind) with its team: \(ok.ai) verified=\(ok.verified)")
            try expect(who(path, .team("ZZZZZZZZZZ")).ai == .unknown, "\(kind) with another team must be unknown")
            try expect(who(path, .unsigned).ai == .unknown, "\(kind) unsigned must be unknown")
            try expect(who(path, .lookupFailed).ai == .unknown, "\(kind) lookup failure must be unknown")
            // Another kind's Team ID does not carry over.
            let wrong = table.first { $0.1 != kind }!.2
            try expect(who(path, .team(wrong)).ai == .unknown, "\(kind) with \(wrong) must be unknown")
        }
        let native = who(codexNative, .team("2DC432GLL2"))
        try expect(native.ai == .codex && native.verified, "codex native with its team is codex, verified")
        // The node script that spawns the native binary is not a codex rule hit by itself.
        let js = who("/opt/homebrew/bin/node", nil)
        try expect(js.ai == .unknown, "a node process without a pi marker is unknown")
        // opencode: ad-hoc signed, nothing to verify.
        let oc = who("/home/u/bin/opencode", .unsigned)
        try expect(oc.ai == .opencode && !oc.verified, "opencode is a kind but unverified: \(oc.ai) \(oc.verified)")
    }

    static func testPiViaNode() throws {
        let t = fakeTabTable(aiPath: "/opt/homebrew/bin/node", team: .unsigned)
        t.argvs[300] = ["node", "/home/u/lib/node_modules/@x/pi-coding-agent/dist/cli.js", "--flag"]
        let c = CallerIdentifier.identify(peerPid: 400, table: t)
        try expect(c.ai == .pi && !c.verified, "pi via node: \(c.ai) verified=\(c.verified)")
        try expect(c.aiPath?.contains("/pi-coding-agent/") == true, "the script is shown: \(c.aiPath ?? "-")")
        let other = fakeTabTable(aiPath: "/opt/homebrew/bin/node", team: .unsigned)
        other.argvs[300] = ["node", "/home/u/app/server.js"]
        try expect(CallerIdentifier.identify(peerPid: 400, table: other).ai == .unknown, "another node script")
        let noArgs = fakeTabTable(aiPath: "/opt/homebrew/bin/node", team: .unsigned)
        try expect(CallerIdentifier.identify(peerPid: 400, table: noArgs).ai == .unknown, "argv unreadable")
    }

    static func testUnverifiedShown() throws {
        let rig = Rig()
        let pi = callerIn(paneA, ai: .pi)
        rig.services.langs = ["en-US"]
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: pi)
        try expect(r.status == "waiting_for_person", "pi may ask: \(r.status)")
        let en = rig.services.presented[0].model
        try expect(!en.verified && en.factEntries.contains { $0.warn && $0.text.contains("unverified (any program could claim to be this)") }, "en line")
        let zh = PanelModel.make(caller: pi, paneFacts: rig.services.facts, sessionName: "sf_s1", apps: [], reason: "", languages: ["zh-Hant-TW"])
        try expect(zh.factLines.contains { $0.contains("未驗證（任何程式都可以冒充）") }, "zh-Hant line")
        let good = PanelModel.make(caller: callerIn(paneA), paneFacts: rig.services.facts, sessionName: "sf_s1", apps: [], reason: "", languages: ["en"])
        try expect(!good.factLines.joined().contains("unverified"), "a verified program has no such line")
        rig.services.results[rig.services.presented[0].id]?(.allow(foreground: false))
        try expect(rig.policy.session(for: paneA)?.verified == false, "the session remembers it is unverified")
        let st = rig.broker.handle(line: req("status"), caller: pi)
        let caller = st.result?["caller"] as? [String: Any]
        let sess = st.result?["session"] as? [String: Any]
        try expect(caller?["verified"] as? Bool == false && sess?["verified"] as? Bool == false, "status reports unverified")
        let st2 = rig.broker.handle(line: req("status"), caller: callerIn(paneB))
        try expect((st2.result?["caller"] as? [String: Any])?["verified"] as? Bool == true, "status reports verified")
    }

    static func testHitTest() throws {
        let frame = CGRect(x: 100, y: 20, width: 80, height: 24)
        try expect(PanelHit.contains(locationInWindow: CGPoint(x: 140, y: 30), controlFrameInWindow: frame), "inside")
        try expect(PanelHit.contains(locationInWindow: CGPoint(x: 100, y: 20), controlFrameInWindow: frame), "corner")
        try expect(!PanelHit.contains(locationInWindow: CGPoint(x: 99, y: 30), controlFrameInWindow: frame), "just left")
        try expect(!PanelHit.contains(locationInWindow: CGPoint(x: 180, y: 30), controlFrameInWindow: frame), "right edge is outside")
        try expect(!PanelHit.contains(locationInWindow: CGPoint(x: 140, y: 200), controlFrameInWindow: frame), "far above")
        try expect(!PanelHit.contains(locationInWindow: CGPoint(x: 10, y: 10), controlFrameInWindow: frame), "elsewhere in the panel")
    }

    // MARK: tab check

    static func testLookAlikeSession() throws {
        let rig = Rig()
        // An AI ran `tmux new-session -d -s sf_s999 ...` on the default server. Its only client is its own.
        rig.inspector.panes = (rig.inspector.panes ?? []) + [TmuxPane(panePid: 230, session: "sf_s999", paneID: "%9")]
        rig.inspector.clients = (rig.inspector.clients ?? []) + [TmuxClient(clientPid: 6000, session: "sf_s999")]
        rig.inspector.responsibleMap[6000] = 230
        rig.inspector.identifiers[230] = "com.apple.zsh"
        let fake = PaneIdentity(serverPid: 100, rootPid: 230, rootStart: 9000)
        let dir = testDir("lookalike")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let logged = Rig(log: AuditLog(dir: dir))
        logged.inspector.panes = rig.inspector.panes
        logged.inspector.clients = rig.inspector.clients
        logged.inspector.responsibleMap = rig.inspector.responsibleMap
        logged.inspector.identifiers = rig.inspector.identifiers
        for r in [rig, logged] {
            let reply = r.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(fake))
            try expect(!reply.ok && reply.status == "not_shellbot_tab", "look-alike: \(reply.status)")
            try expect(r.services.presented.isEmpty && !r.policy.hasAnyPending, "no panel, no approval")
        }
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8)
        try expect(text.contains("refused:not_shellbot_tab"), "log decision")
        // A refusal does not use up the hourly limit.
        for _ in 0..<12 { _ = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(fake)) }
        rig.inspector.responsibleMap[6000] = 77
        let ok = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(fake))
        try expect(ok.status == "waiting_for_person", "once a ShellBot client is there: \(ok.status)")
        // A pane that tmux does not list at all.
        let ghost = PaneIdentity(serverPid: 100, rootPid: 999, rootStart: 1)
        try expect(rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(ghost)).status == "not_shellbot_tab", "unlisted pane")
        // A session with no client at all.
        let lonely = Rig()
        lonely.inspector.clients = []
        try expect(lonely.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA)).status == "not_shellbot_tab", "no clients")
        // A client whose owner is the app, but under another identifier.
        let other = Rig()
        other.inspector.identifiers[77] = "com.example.other"
        try expect(other.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA)).status == "not_shellbot_tab", "other identifier")
    }

    static func testRealTab() throws {
        let rig = Rig()
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "reason": "x"]), caller: callerIn(paneA))
        try expect(r.ok && r.status == "waiting_for_person", "real tab: \(r.status)")
        try expect(rig.services.presented.first?.model.sessionName == "sf_s1", "session name comes from tmux")
        // Two clients, only one of them ShellBot's: enough.
        let two = Rig()
        two.inspector.clients = [TmuxClient(clientPid: 7000, session: "sf_s1"), TmuxClient(clientPid: 5000, session: "sf_s1")]
        two.inspector.responsibleMap[7000] = 7000
        try expect(two.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA)).ok, "one ShellBot client is enough")
    }

    static func testPanelMarksUnusual() throws {
        func model(session: String, root: String, args: [String] = []) -> PanelModel {
            PanelModel.make(caller: callerIn(paneA), paneFacts: PaneFacts(command: ([root] + args).joined(separator: " "), cwd: "/w", rootPath: root, rootArgs: [root] + args),
                            sessionName: session, apps: [], reason: "", languages: ["en"])
        }
        let bad = model(session: "x", root: "/tmp/evil", args: ["--steal"])
        try expect(bad.sessionNameUnusual && bad.commandUnusual, "x and /tmp/evil must be flagged")
        let warned = bad.factEntries.filter { $0.warn }.map { $0.text }
        try expect(warned.count == 2, "two red lines, got \(warned)")
        try expect(warned.contains { $0.contains("x") && $0.contains("unusual") } && warned.contains { $0.contains("/tmp/evil") && $0.contains("--steal") }, "red lines: \(warned)")
        for name in ["sf_s1", "sf_s999", "sf_s0"] { try expect(!model(session: name, root: "/bin/zsh").sessionNameUnusual, "\(name) is usual") }
        for name in ["x", "sf_s", "sf_sx", "sf_s1 ", "sf_s1\nx", "sf_s-1", "SF_S1", ""] { try expect(model(session: name, root: "/bin/zsh").sessionNameUnusual, "\(name.debugDescription) is unusual") }
        for root in ["/bin/zsh", "/bin/bash", "/bin/sh", "/opt/homebrew/bin/fish", claudePath, codexNative, "/home/u/bin/grok", "/home/u/bin/agy", "/home/u/bin/opencode"] {
            try expect(!model(session: "sf_s1", root: root).commandUnusual, "\(root) is usual")
        }
        try expect(!model(session: "sf_s1", root: "/opt/homebrew/bin/node", args: ["/x/pi-coding-agent/cli.js"]).commandUnusual, "pi via node is usual")
        for root in ["/opt/homebrew/bin/node", "/usr/bin/python3", "/tmp/zsh-lookalike/evil", "/usr/bin/ssh"] {
            try expect(model(session: "sf_s1", root: root, args: ["x.js"]).commandUnusual, "\(root) is unusual")
        }
        // The command line is argv only, one line, and shown in full (up to 400 characters).
        let long = model(session: "sf_s1", root: "/bin/zsh", args: [String(repeating: "a", count: 600), "line\nbreak"])
        try expect(long.paneCommand.count == 400 && !long.paneCommand.contains("\n"), "command is one line and bounded")
        // Through the broker: the name comes from tmux, the flags reach the model.
        let rig = Rig()
        rig.inspector.panes = [TmuxPane(panePid: 200, session: "x", paneID: "%0")]
        rig.inspector.clients = [TmuxClient(clientPid: 5000, session: "x")]
        rig.services.facts = PaneFacts(command: "/tmp/evil -q", cwd: "/w", rootPath: "/tmp/evil", rootArgs: ["/tmp/evil", "-q"])
        _ = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        let m = rig.services.presented.first?.model
        try expect(m?.sessionNameUnusual == true && m?.commandUnusual == true && m?.sessionName == "x", "flags through the broker")
    }

    static func testTabRecheck() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let calls = rig.inspector.paneCalls
        // Within 5 s the cached answer is used, even if the client has gone.
        rig.inspector.clients = []
        rig.clock.t += 4
        try expect(rig.broker.handle(line: req("apps"), caller: a).ok, "cached at 4 s")
        try expect(rig.inspector.paneCalls == calls, "no new tmux query inside 5 s")
        rig.clock.t += 2
        let r = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!r.ok && r.status == "not_shellbot_tab", "re-checked after 5 s: \(r.status)")
        try expect(rig.inspector.paneCalls == calls + 1, "one query")
        try expect(rig.policy.session(for: paneA) == nil, "the session ends when the tab is not a ShellBot tab any more")
        // Two calls in a row cost one query.
        let rig2 = Rig()
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 2") }
        rig2.clock.t += 6
        let before = rig2.inspector.paneCalls
        _ = rig2.broker.handle(line: req("apps"), caller: a)
        _ = rig2.broker.handle(line: req("apps"), caller: a)
        try expect(rig2.inspector.paneCalls == before + 1, "cache per pane")
    }

    static func testTabCheckFails() throws {
        let rig = Rig()
        rig.inspector.panes = nil
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(!r.ok && r.status == "tab_check_failed", "no tmux answer: \(r.status)")
        try expect(rig.services.presented.isEmpty, "no panel")
        let rig2 = Rig()
        guard rig2.grant(callerIn(paneA)) != nil else { throw TestFailure(message: "no session") }
        rig2.inspector.clients = nil
        rig2.clock.t += 6
        let a = rig2.broker.handle(line: req("apps"), caller: callerIn(paneA))
        try expect(!a.ok && a.status == "tab_check_failed", "apps: \(a.status)")
        try expect(rig2.policy.session(for: paneA) != nil, "a failed lookup refuses but does not end the session")
    }

    // MARK: sessions

    static func testWait() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        let id = r.result?["approval_id"] as? String ?? ""
        try expect(rig.broker.handle(line: req("wait", ["approval_id": id]), caller: a).status == "still_waiting", "still_waiting")
        let other = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: callerIn(paneB))
        try expect(!other.ok && other.status == "not_your_approval", "other pane: \(other.status)")
        try expect(rig.broker.handle(line: req("wait", ["approval_id": "a-nope"]), caller: a).status == "unknown_approval", "unknown id")
        try expect(rig.broker.handle(line: req("wait"), caller: a).status == "bad_args", "no id")
        rig.services.results[id]?(.allow(foreground: false))
        let ok = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: a)
        try expect(ok.ok && ok.status == "approved", "approved: \(ok.status)")
        let sess = ok.result?["session"] as? [String: Any]
        try expect((sess?["seconds_left"] as? Int) == 900, "seconds_left \(String(describing: sess?["seconds_left"]))")
        // denied
        let rig2 = Rig()
        let id2 = rig2.deny(a) ?? ""
        let d = rig2.broker.handle(line: req("wait", ["approval_id": id2]), caller: a)
        try expect(!d.ok && d.status == "denied", "denied: \(d.status)")
        // expired
        let rig3 = Rig()
        let r3 = rig3.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        let id3 = r3.result?["approval_id"] as? String ?? ""
        rig3.clock.t += 300
        let e = rig3.broker.handle(line: req("wait", ["approval_id": id3]), caller: a)
        try expect(!e.ok && e.status == "expired", "expired: \(e.status)")
        rig3.broker.tick()
        let again = rig3.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        try expect(again.status == "waiting_for_person", "an expired approval does not start the cooldown: \(again.status)")
    }

    static func testExpiryAndStop() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        guard let s = rig.grant(a) else { throw TestFailure(message: "no session") }
        try expect(s.expiresAt - s.startedAt == 900, "default 900 s")
        rig.clock.t += 899
        try expect(rig.broker.handle(line: req("apps"), caller: a).ok, "still live at 899 s")
        rig.clock.t += 2
        let r = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!r.ok && r.status == "no_session", "expired: \(r.status)")
        // stop
        guard rig.grant(a) != nil else { throw TestFailure(message: "no second session") }
        let st = rig.broker.handle(line: req("stop"), caller: a)
        try expect(st.ok && st.status == "stopped" && (st.result?["had_session"] as? Bool) == true, "stop: \(st.status)")
        try expect(rig.policy.session(for: paneA) == nil, "session is gone after stop")
        // stop also cancels a pending approval of the same pane, without the cooldown
        let p = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        let pid = p.result?["approval_id"] as? String ?? ""
        _ = rig.broker.handle(line: req("stop"), caller: a)
        try expect(rig.services.dismissed.contains(pid), "panel closed")
        try expect(!rig.policy.hasAnyPending, "nothing pending after stop")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        try expect(again.status == "waiting_for_person", "stop is not a deny: \(again.status)")
    }

    static func testApps() throws {
        let rig = Rig()
        rig.services.running = [
            RunningApp(name: "Notes", bundleID: "com.apple.Notes", pid: 50, active: true),
            RunningApp(name: "Safari", bundleID: "com.apple.Safari", pid: 51, active: false),
        ]
        let a = callerIn(paneA)
        let none = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!none.ok && none.status == "no_session", "without a session: \(none.status)")
        guard rig.grant(a, apps: ["com.apple.Notes", "com.apple.TextEdit"]) != nil else { throw TestFailure(message: "no session") }
        let r = rig.broker.handle(line: req("apps"), caller: a)
        let list = r.result?["apps"] as? [[String: Any]] ?? []
        try expect(r.ok && list.count == 1, "only the session's running apps: \(list)")
        try expect(list.first?["bundle_id"] as? String == "com.apple.Notes" && list.first?["pid"] as? Int == 50
                   && list.first?["name"] as? String == "Notes" && list.first?["active"] as? Bool == true, "fields \(list)")
        // L1 stays available while a new approval is pending.
        _ = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        try expect(rig.broker.handle(line: req("apps"), caller: a).ok, "apps while pending")
    }

    static func testStopKeyUnavailable() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        rig.services.stopKeyOK = false
        let r = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!r.ok && r.status == "stop_key_unavailable", "apps: \(r.status)")
        let st = rig.broker.handle(line: req("status"), caller: a)
        try expect(st.ok && (st.result?["stop_key_ok"] as? Bool) == false, "status still works and says so")
    }

    static func testEndAll() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        let id = r.result?["approval_id"] as? String ?? ""
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(rig.policy.session(for: paneA) == nil, "sessions ended")
        try expect(!rig.policy.hasAnyPending && rig.services.dismissed.contains(id), "pending denied and panel closed")
        let wait = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: callerIn(paneB))
        try expect(wait.status == "denied", "wait after the stop key: \(wait.status)")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        try expect(again.status == "cooldown", "the stop key counts as a deny: \(again.status)")
        // Sleep or lock: ends sessions but the person did not say no.
        let rig2 = Rig()
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 2") }
        rig2.broker.endAll(reason: "screen_locked", personDenied: false)
        try expect(rig2.policy.session(for: paneA) == nil, "lock ends the session")
        try expect(rig2.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a).status == "waiting_for_person", "no cooldown after a lock")
    }
}
#endif
