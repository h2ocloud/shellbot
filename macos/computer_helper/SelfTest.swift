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

func quotedValue(_ text: String) -> String {
    guard let a = text.firstIndex(of: "\""), let b = text[text.index(after: a)...].firstIndex(of: "\"") else { return "" }
    return String(text[text.index(after: a)..<b])
}

final class FakeTable: ProcessTable {
    var procs: [Int32: ProcInfo] = [:]
    var signings: [Int32: Signing] = [:]
    var sockets: [Int32: [String]] = [:]
    var argvs: [Int32: [String]] = [:]
    var cdhashes: [Int32: String] = [:]
    var unixSocks: [Int32: [UnixSocket]] = [:]
    var idents: [Int32: String] = [:]
    var responsibles: [Int32: Int32] = [:]
    /// Processes whose running image fails every strict check, whatever their file says.
    var dynamicFails: Set<Int32> = []
    var strictCalls: [(pid: Int32, requirement: String)] = []
    func socketPaths(_ pid: Int32) -> [String] { sockets[pid] ?? [] }
    func unixSockets(_ pid: Int32) -> [UnixSocket] { unixSocks[pid] ?? [] }
    func args(_ pid: Int32) -> [String]? { argvs[pid] }
    func add(_ pid: Int32, ppid: Int32, path: String, start: Int64 = 5000) {
        procs[pid] = ProcInfo(pid: pid, ppid: ppid, start: start + Int64(pid), path: path)
    }
    func info(_ pid: Int32) -> ProcInfo? { procs[pid] }
    func signing(_ pid: Int32) -> Signing { signings[pid] ?? .unsigned }
    func allPids() -> [Int32] { Array(procs.keys) }
    func runningCDHash(_ pid: Int32) -> String? { cdhashes[pid] }
    func responsible(for pid: Int32) -> Int32 { responsibles[pid] ?? 0 }
    func strictCheck(_ pid: Int32, requirement: String) -> Bool {
        strictCalls.append((pid, requirement))
        if dynamicFails.contains(pid) { return false }
        if requirement.hasPrefix("cdhash H\"") { return cdhashes[pid] == quotedValue(requirement) }
        if requirement.hasPrefix("identifier \"") { return idents[pid] == quotedValue(requirement) }
        if requirement.contains("leaf[subject.OU] = \"") {
            let team = String(requirement[requirement.range(of: "leaf[subject.OU] = ")!.upperBound...])
            return signings[pid] == .team(quotedValue(team))
        }
        return false
    }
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
    func presentPanel(panelId: String, model: PanelModel, onResult: @escaping (PanelResult) -> Void,
                      onIgnored: @escaping (String) -> Void) {
        presented.append((panelId, model))
        results[panelId] = onResult
    }
    func dismissPanel(panelId: String) { dismissed.append(panelId) }
    /// "Hand it all over": the timers asked for; a test fires one with `results[id]?(.unanswered)`.
    var unansweredTimers: [(String, TimeInterval)] = []
    func closeUnanswered(panelId: String, after seconds: TimeInterval) { unansweredTimers.append((panelId, seconds)) }
    var sitesText: String? = nil
    var summaries: [[String]] = []
    func internalSitesText() -> String? { sitesText }
    var summaryClosers: [() -> Void] = []
    func presentGrantSummary(lines: [String], closeTitle: String, onClose: @escaping () -> Void) {
        summaries.append(lines)
        summaryClosers.append(onClose)
    }
    var badge: String?
    var badgeSets = 0
    func setGrantBadge(text: String?, stopTitle: String) { badge = text; badgeSets += 1 }
    var summariesOpen = 0
}

// The test base may sit behind a symlink (/var -> /private/var); the folder is compared after realpath.
let tmuxX: String = {
    // The folder must exist before it is resolved, or the answer would change once something creates it.
    _ = Paths.makeDirs(Paths.tmuxDirs[0] + "3.6a/bin")
    return canonicalPath(Paths.tmuxDirs[0] + "3.6a/bin") + "/tmux"
}()
let hashH1 = String(repeating: "a1", count: 20)
let hashH2 = String(repeating: "b2", count: 20)

final class FakeRunner: TmuxRunner {
    var panes: [TmuxPane]? = [TmuxPane(panePid: 200, sessionID: "$1", sessionName: "sf_s1", paneID: "%0"),
                              TmuxPane(panePid: 210, sessionID: "$2", sessionName: "sf_s2", paneID: "%1")]
    var clients: [TmuxClient]? = [TmuxClient(clientPid: 5000, sessionID: "$1", sessionName: "sf_s1"),
                                  TmuxClient(clientPid: 5001, sessionID: "$2", sessionName: "sf_s2")]
    /// What the file on disk really is, per path; a path that is not listed matches whatever is pinned.
    var fileHash: [String: String] = [:]
    var fail = false
    var ran: [(path: String, pin: String, args: [String])] = []
    var paneCalls = 0

    func run(path: String, cdhash: String, arguments: [String]) -> RunResult {
        ran.append((path, cdhash, arguments))
        if let h = fileHash[path], h != cdhash { return .changed }
        if fail { return .failed }
        if arguments.contains("list-panes") {
            paneCalls += 1
            guard let p = panes else { return .failed }
            return .output(p.map { "\($0.panePid)\t\($0.sessionID)\t\($0.sessionName)\t\($0.paneID)" }.joined(separator: "\n"))
        }
        if arguments.contains("list-clients") {
            guard let c = clients else { return .failed }
            return .output(c.map { "\($0.clientPid)\t\($0.sessionID)\t\($0.sessionName)" }.joined(separator: "\n"))
        }
        return .failed
    }
}

/// Stands in for the kqueue exit watch: a test fires the exit of a pid by hand.
final class FakeWatcher: ExitWatcher {
    var handlers: [Int32: () -> Void] = [:]
    /// Pids that are already gone when the watch is registered.
    var gone: Set<Int32> = []
    func watch(pid: Int32, onExit: @escaping () -> Void) -> Bool {
        if gone.contains(pid) { return false }
        handlers[pid] = onExit
        return true
    }
    func fire(_ pid: Int32) { handlers[pid]?() }
}

final class FakePeer: SocketPeerProbe {
    var pids: [Int32?] = []
    var fixed: Int32? = 100
    var calls = 0
    func peerPid(ofSocket path: String) -> Int32? {
        defer { calls += 1 }
        return calls < pids.count ? pids[calls] : fixed
    }
}

/// A machine that has ShellBot running with tmux tabs: launcher 77, main 78, the tab server 100,
/// pane roots 200 and 210, and the tab clients 5000 and 5001, all on tmux image H1.
func tabWorld() -> FakeTable {
    let t = FakeTable()
    t.add(77, ppid: 1, path: "/Applications/ShellBot.app/Contents/MacOS/shellframe")
    t.idents[77] = quotedValue(Paths.shellbotRequirement)
    t.add(78, ppid: 77, path: "/x/.venv/bin/python")
    t.responsibles[78] = 77
    t.add(100, ppid: 1, path: tmuxX)
    t.cdhashes[100] = hashH1
    t.sockets[100] = [Paths.tmuxSocket]
    // The server holds the accepted ends of its clients' connections (pcb 9001, 9002) and the listening one.
    t.unixSocks[100] = [UnixSocket(pcb: 9000, connPcb: 0, path: Paths.tmuxSocket),
                        UnixSocket(pcb: 9001, connPcb: 8001, path: ""), UnixSocket(pcb: 9002, connPcb: 8002, path: "")]
    for pid: Int32 in [200, 210] { t.add(pid, ppid: 100, path: "/bin/zsh") }
    for (pid, own, theirs) in [(Int32(5000), UInt64(8001), UInt64(9001)), (5001, 8002, 9002)] {
        t.add(pid, ppid: 78, path: tmuxX)
        t.cdhashes[pid] = hashH1
        t.unixSocks[pid] = [UnixSocket(pcb: own, connPcb: theirs, path: "")]
    }
    return t
}

let paneA = PaneIdentity(serverPid: 100, rootPid: 200, rootStart: 7000)
let paneB = PaneIdentity(serverPid: 100, rootPid: 210, rootStart: 7100)

func callerIn(_ pane: PaneIdentity?, ai: AIKind = .claude, serverPath: String = tmuxX) -> CallerInfo {
    guard let pane = pane else { return .notInTab(peerPid: 999) }
    return CallerInfo(peerPid: 999, kind: .inTab, pane: pane, ai: ai, aiPath: "/opt/x/claude/versions/9.9.9",
                      aiTeamID: ai == .claude ? AITable.claudeTeamID : nil,
                      verified: ai != .pi && ai != .opencode && ai != .unknown,
                      paneRootPid: pane.rootPid, paneRootPath: "/bin/zsh", tmuxServerPath: serverPath)
}

func req(_ tool: String, _ args: [String: Any] = [:], id: Any = "r1") -> Data {
    (try? JSONSerialization.data(withJSONObject: ["id": id, "tool": tool, "args": args])) ?? Data()
}

struct Rig {
    let clock = TestClock()
    let services = FakeServices()
    let policy: PolicyEngine
    let broker: Broker
    let table = tabWorld()
    let runner = FakeRunner()
    let peer = FakePeer()
    let trust = TmuxTrustStore(path: Paths.base + "/tmux-trust-" + UUID().uuidString.prefix(8))
    init(log: AuditLog? = nil) {
        let c = clock
        policy = PolicyEngine(now: { c.now() })
        let tabs = TabVerifier(table: table, runner: runner, peer: peer, now: { c.now() })
        broker = Broker(policy: policy, services: services, log: log, tabs: tabs, trust: trust, now: { c.now() })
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
        ("test_expired_approval_is_not_a_deny", testExpiredIsNotDeny),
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
        ("test_voice_tool_only_ends_and_reads_counts", testVoiceTool),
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
        ("test_fake_tmux_script_is_never_run", testFakeScriptNeverRun),
        ("test_fake_tmux_binary_is_never_run", testFakeBinaryNeverRun),
        ("test_zshrc_child_is_not_a_shellbot_client", testZshrcChild),
        ("test_tmux_drift_fails_closed", testTmuxDrift),
        ("test_tmux_upgrade_refused_until_restart", testUpgradeRefusedUntilRestart),
        ("test_runner_times_out_and_reaps", testRunnerTimesOut),
        ("test_runner_environment_is_minimal", testRunnerEnvironment),
        ("test_socket_peer_probe_returns_listener_pid", testPeerProbe),
        ("test_ai_kind_uses_strict_dynamic_check", testStrictAIKind),
        ("test_real_strict_check_on_own_process", testRealStrictCheck),
        ("test_occlusion_blocks_clicks", testOcclusion),
        ("test_cover_over_facts_area_blocks_allow", testCoverOverFactsBlocksAllow),
        ("test_cover_removed_between_down_and_up_is_rejected", testCoverRemovedBetweenDownAndUp),
        ("test_click_too_soon_after_cover_is_rejected", testClickTooSoonAfterCover),
        ("test_clean_press_is_accepted", testCleanPressAccepted),
        ("test_spawned_child_has_no_extra_descriptors", testSpawnedChildHasNoExtraDescriptors),
        ("test_peer_probe_gives_up_on_a_full_backlog", testPeerProbeGivesUpOnAFullBacklog),
        ("test_repeated_client_pid_is_refused", testRepeatedClientPidRefused),
        ("test_client_must_be_connected_to_the_server", testClientMustBeConnectedToServer),
        ("test_real_unix_socket_pairing_in_process_table", testRealUnixSocketPairing),
        ("test_tmux_change_is_shown_and_recorded_on_approval", testTmuxChangeShownAndRecorded),
        ("test_tmux_cdhash_is_logged", testTmuxCDHashIsLogged),
        ("test_old_bookkeeping_is_pruned", testOldBookkeepingIsPruned),
        ("test_new_window_does_not_reset_cooldown", testNewWindowKeepsCooldown),
        ("test_global_rate_limit", testGlobalRateLimit),
        ("test_three_denies_lock_out", testThreeDeniesLockOut),
        ("test_helper_exits_when_shellbot_exits", testHelperExitsWhenShellBotExits),
        ("test_helper_exits_without_shellbot_at_start", testHelperExitsWithoutShellBot),
        ("test_shellbot_exit_cancels_sessions_without_cooldown", testShellBotExitCancelsWithoutCooldown),
        ("test_launcher_rule_is_the_tab_checks_rule", testLauncherRuleIsShared),
        ("test_ask_human_freezes_session_until_handed_back", testAskHumanFreezes),
        ("test_ask_human_needs_hardware_click", testAskHumanNeedsHardwareClick),
        ("test_ask_human_ends_without_cooldown", testAskHumanEndsWithoutCooldown),
        ("test_ask_human_is_l0_and_needs_a_session", testAskHumanNeedsSession),
    ]

    static func run() -> Int32 {
        var passed = 0
        var failed = 0
        for (name, body) in tests + liveTests + webTests + typingTests + grantTests {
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
            // Another pane's live session is frozen too while this approval waits.
            let otherRig = Rig()
            guard let other = otherRig.grant(callerIn(paneB), foreground: foreground) else { throw TestFailure(message: "no session for B") }
            _ = otherRig.broker.handle(line: req("session_request", ["apps": ["com.apple.TextEdit"]]), caller: callerIn(paneA))
            for mode in [Mode.background, .foreground] {
                for tier in [Tier.L2, .L2F, .L3] {
                    let d = otherRig.policy.allowed(tier: tier, session: other, mode: mode)
                    try expect(d == .frozen, "second pane: foregroundAllowed=\(foreground) \(tier) \(mode): \(d)")
                }
                try expect(otherRig.policy.allowed(tier: .L1, session: other, mode: mode) == .allow, "second pane: L1 stays allowed")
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

    /// 12/17 on the real machine: an approval nobody answered timed out, its panel closed, and the log said "denied".
    /// It never counted as one (no cooldown, no lockout step); now the log says so too.
    static func testExpiredIsNotDeny() throws {
        let dir = testDir("expired")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir, now: { Date(timeIntervalSince1970: 1_800_000_000) }))
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no approval: \(r.status)") }
        rig.clock.t += rig.policy.limits.approvalTimeout + 1
        rig.broker.tick()
        rig.services.results[id]?(.deny)      // the panel closing reports as a "no"
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.first.flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        let panelLines = text.split(separator: "\n").filter { $0.contains("\"tool\":\"panel\"") }
        try expect(panelLines.contains { $0.contains("\"decision\":\"expired\"") }, "the timeout is logged: \(panelLines)")
        try expect(!panelLines.contains { $0.contains("\"decision\":\"denied\"") }, "no denial logged: \(panelLines)")
        try expect(panelLines.contains { $0.contains("closed_after_expired") }, "the closed panel says why: \(panelLines)")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(again.status == "waiting_for_person", "no cooldown after a timeout: \(again.status)")
    }

    static func testTenPerHour() throws {
        let rig = Rig()
        let caller = callerIn(paneA)
        for i in 0..<10 {
            let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: caller)
            try expect(r.status == "waiting_for_person", "request \(i + 1): \(r.status)")
            rig.services.results[rig.services.presented.last!.id]?(.allow(foreground: false))
            rig.clock.t += 301
        }
        let eleventh = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: caller)
        try expect(eleventh.status == "rate_limited", "11th within the hour: \(eleventh.status)")
        let st = rig.broker.handle(line: req("status"), caller: caller)
        let limit = st.result?["limit"] as? [String: Any]
        try expect(limit?["code"] as? String == "rate_limited", "status shows the active limit: \(String(describing: limit))")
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
    // The server holds the accepted ends of its clients' connections (pcb 9001, 9002) and the listening one.
    t.unixSocks[100] = [UnixSocket(pcb: 9000, connPcb: 0, path: Paths.tmuxSocket),
                        UnixSocket(pcb: 9001, connPcb: 8001, path: ""), UnixSocket(pcb: 9002, connPcb: 8002, path: "")]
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
        // The server's path is data about the caller, never something to run (see test_fake_tmux_*_is_never_run).
        let evil = Rig()
        let evilCaller = callerIn(paneA, serverPath: "/tmp/evil/tmux")
        _ = evil.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: evilCaller)
        try expect(!evil.runner.ran.isEmpty && evil.runner.ran.allSatisfy { $0.path == tmuxX && $0.pin == hashH1 },
                   "only the clients' image is run: \(evil.runner.ran.map { $0.path })")
        try expect(!evil.runner.ran.contains { $0.path.contains("evil") }, "the caller's server path must never be run")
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

    static func ask(_ rig: Rig, _ caller: CallerInfo) -> Reply {
        rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "reason": "x"]), caller: caller)
    }

    static func testLookAlikeSession() throws {
        func world() -> Rig {
            let rig = Rig()
            // An AI ran `tmux new-session -d -s sf_s999 ...` on the default server. The only client of
            // that session is its own, a child of the pane process, not of the ShellBot app.
            rig.table.add(230, ppid: 100, path: "/bin/zsh")
            rig.table.add(6000, ppid: 230, path: tmuxX)
            rig.table.cdhashes[6000] = hashH1
            rig.runner.panes = (rig.runner.panes ?? []) + [TmuxPane(panePid: 230, sessionID: "$9", sessionName: "sf_s999", paneID: "%9")]
            rig.runner.clients = (rig.runner.clients ?? []) + [TmuxClient(clientPid: 6000, sessionID: "$9", sessionName: "sf_s999")]
            return rig
        }
        let fake = PaneIdentity(serverPid: 100, rootPid: 230, rootStart: 9000)
        let dir = testDir("lookalike")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = world()
        let logged = Rig(log: AuditLog(dir: dir))
        logged.table.add(230, ppid: 100, path: "/bin/zsh")
        logged.table.add(6000, ppid: 230, path: tmuxX)
        logged.table.cdhashes[6000] = hashH1
        logged.runner.panes = rig.runner.panes
        logged.runner.clients = rig.runner.clients
        for r in [rig, logged] {
            let reply = ask(r, callerIn(fake))
            try expect(!reply.ok && reply.status == "not_shellbot_tab", "look-alike: \(reply.status)")
            try expect(r.services.presented.isEmpty && !r.policy.hasAnyPending, "no panel, no approval")
        }
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8)
        try expect(text.contains("refused:not_shellbot_tab"), "log decision")
        // A refusal does not use up any limit.
        for _ in 0..<12 { _ = ask(rig, callerIn(fake)) }
        rig.table.add(6000, ppid: 78, path: tmuxX)   // now it is a client of the app
        rig.table.unixSocks[6000] = [UnixSocket(pcb: 8003, connPcb: 9001, path: "")]
        let ok = ask(rig, callerIn(fake))
        try expect(ok.status == "waiting_for_person", "once a ShellBot client is attached: \(ok.status)")
        // A pane that tmux does not list, one that is not under the server, a session with no client, a client tmux names but we do not trust.
        let ghost = PaneIdentity(serverPid: 100, rootPid: 999, rootStart: 1)
        try expect(ask(Rig(), callerIn(ghost)).status == "not_shellbot_tab", "unlisted pane")
        let outside = Rig()
        outside.table.add(240, ppid: 1, path: "/bin/zsh")
        outside.runner.panes = [TmuxPane(panePid: 240, sessionID: "$1", sessionName: "sf_s1", paneID: "%7")]
        try expect(ask(outside, callerIn(PaneIdentity(serverPid: 100, rootPid: 240, rootStart: 1))).status == "not_shellbot_tab", "a pane that is not a child of the server")
        let lonely = Rig()
        lonely.runner.clients = []
        try expect(ask(lonely, callerIn(paneA)).status == "not_shellbot_tab", "no clients")
        let untrusted = Rig()
        untrusted.runner.clients = [TmuxClient(clientPid: 7000, sessionID: "$1", sessionName: "sf_s1")]
        try expect(ask(untrusted, callerIn(paneA)).status == "not_shellbot_tab", "a client pid tmux prints but the process table does not trust")
        let otherSession = Rig()
        otherSession.runner.clients = [TmuxClient(clientPid: 5001, sessionID: "$2", sessionName: "sf_s2")]
        try expect(ask(otherSession, callerIn(paneA)).status == "not_shellbot_tab", "the trusted client is on another session")
    }

    static func testRealTab() throws {
        let rig = Rig()
        let r = ask(rig, callerIn(paneA))
        try expect(r.ok && r.status == "waiting_for_person", "real tab: \(r.status)")
        try expect(rig.services.presented.first?.model.sessionName == "sf_s1", "session name comes from tmux")
        try expect(rig.runner.ran.count == 2 && rig.runner.ran.allSatisfy { $0.path == tmuxX && $0.pin == hashH1 }, "two queries, both with the pinned image")
        try expect(rig.runner.ran.allSatisfy { $0.args.starts(with: ["-S", Paths.tmuxSocket]) }, "pinned to the default socket")
        // Two clients on the session, only one of them ShellBot's: enough.
        let two = Rig()
        two.runner.clients = [TmuxClient(clientPid: 7000, sessionID: "$1", sessionName: "sf_s1"), TmuxClient(clientPid: 5000, sessionID: "$1", sessionName: "sf_s1")]
        try expect(ask(two, callerIn(paneA)).ok, "one ShellBot client is enough")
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
        let long = model(session: "sf_s1", root: "/bin/zsh", args: [String(repeating: "a", count: 600), "line\nbreak"])
        try expect(long.paneCommand.count == 400 && !long.paneCommand.contains("\n"), "command is one line and bounded")
        // Through the broker: the name comes from tmux, the flags reach the model.
        let rig = Rig()
        rig.runner.panes = [TmuxPane(panePid: 200, sessionID: "$1", sessionName: "x", paneID: "%0")]
        rig.runner.clients = [TmuxClient(clientPid: 5000, sessionID: "$1", sessionName: "x")]
        rig.services.facts = PaneFacts(command: "/tmp/evil -q", cwd: "/w", rootPath: "/tmp/evil", rootArgs: ["/tmp/evil", "-q"])
        _ = ask(rig, callerIn(paneA))
        let m = rig.services.presented.first?.model
        try expect(m?.sessionNameUnusual == true && m?.commandUnusual == true && m?.sessionName == "x", "flags through the broker")
    }

    static func testTabRecheck() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let calls = rig.runner.paneCalls
        // Within 5 s the cached answer is used, even if the client has gone.
        rig.runner.clients = []
        rig.clock.t += 4
        try expect(rig.broker.handle(line: req("apps"), caller: a).ok, "cached at 4 s")
        try expect(rig.runner.paneCalls == calls, "no new tmux query inside 5 s")
        rig.clock.t += 2
        let r = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!r.ok && r.status == "not_shellbot_tab", "re-checked after 5 s: \(r.status)")
        try expect(rig.runner.paneCalls == calls + 1, "one query")
        try expect(rig.policy.session(for: paneA) == nil, "the session ends when the tab is not a ShellBot tab any more")
        let rig2 = Rig()
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 2") }
        rig2.clock.t += 6
        let before = rig2.runner.paneCalls
        _ = rig2.broker.handle(line: req("apps"), caller: a)
        _ = rig2.broker.handle(line: req("apps"), caller: a)
        try expect(rig2.runner.paneCalls == before + 1, "cache per pane")
    }

    static func testTabCheckFails() throws {
        let rig = Rig()
        rig.runner.fail = true
        let r = ask(rig, callerIn(paneA))
        try expect(!r.ok && r.status == "tab_check_failed", "tmux gives nothing: \(r.status)")
        try expect(rig.services.presented.isEmpty, "no panel")
        // The socket is held by another process than the tab's server, before or after the query.
        let before = Rig()
        before.peer.fixed = 555
        try expect(ask(before, callerIn(paneA)).status == "tab_check_failed", "peer differs before the query")
        try expect(before.runner.ran.isEmpty, "and tmux is not even started")
        let after = Rig()
        after.peer.pids = [100, 555]
        try expect(ask(after, callerIn(paneA)).status == "tab_check_failed", "peer differs after the query")
        try expect(after.services.presented.isEmpty, "no panel")
        let nopeer = Rig()
        nopeer.peer.fixed = nil
        try expect(ask(nopeer, callerIn(paneA)).status == "tab_check_failed", "no peer pid")
        let rig2 = Rig()
        guard rig2.grant(callerIn(paneA)) != nil else { throw TestFailure(message: "no session") }
        rig2.runner.panes = nil
        rig2.clock.t += 6
        let a = rig2.broker.handle(line: req("apps"), caller: callerIn(paneA))
        try expect(!a.ok && a.status == "tab_check_failed", "apps: \(a.status)")
        try expect(rig2.policy.session(for: paneA) != nil, "a failed lookup refuses but does not end the session")
    }

    // MARK: C1: never run a path from the caller's ancestry

    static func scan(_ t: FakeTable) -> ClientScan {
        TrustedClients.scan(table: t, requirement: Paths.shellbotRequirement, tmuxDirs: Paths.tmuxDirs)
    }

    static func testZshrcChild() throws {
        guard case .trusted(let good) = scan(tabWorld()) else { throw TestFailure(message: "the plain world must have trusted clients") }
        try expect(good.clientPids == [5000, 5001] && good.path == canonicalPath(tmuxX) && good.cdhash == hashH1, "trusted set \(good)")
        // A client started from ~/.zshrc: its parent is a shell, whatever that shell's parent is.
        let a = tabWorld()
        for pid: Int32 in [5000, 5001] { a.procs.removeValue(forKey: pid) }
        a.add(300, ppid: 100, path: "/bin/zsh")          // a shell in a tab
        a.add(301, ppid: 300, path: tmuxX); a.cdhashes[301] = hashH1
        try expect(scan(a) == .none, "a client whose parent is a shell in a tab is not trusted")
        let b = tabWorld()
        for pid: Int32 in [5000, 5001] { b.procs.removeValue(forKey: pid) }
        b.add(302, ppid: 78, path: "/bin/zsh")           // a shell the app itself started
        b.add(303, ppid: 302, path: tmuxX); b.cdhashes[303] = hashH1
        b.responsibles[302] = 77
        try expect(scan(b) == .none, "a client under a shell under the main process is not trusted")
        // The launcher must have ppid 1.
        let c = tabWorld()
        c.procs[77] = ProcInfo(pid: 77, ppid: 50, start: 1, path: c.procs[77]!.path)
        c.add(50, ppid: 1, path: "/bin/zsh")
        try expect(scan(c) == .none, "a launcher whose ppid is not 1 is not trusted")
        // ... pass the strict check on the running image.
        let d = tabWorld()
        d.dynamicFails = [77]
        try expect(scan(d) == .none, "a launcher that fails the strict dynamic check is not trusted")
        let d2 = tabWorld()
        d2.idents[77] = "com.example.other"
        try expect(scan(d2) == .none, "a launcher with another identifier is not trusted")
        // The main process must be the one macOS holds the launcher responsible for.
        let e = tabWorld()
        e.responsibles[78] = 1
        try expect(scan(e) == .none, "responsible(P) must be L")
        // The client binary must live in a package folder.
        let f = tabWorld()
        for pid: Int32 in [5000, 5001] { f.procs[pid] = ProcInfo(pid: pid, ppid: 78, start: 1, path: "/tmp/evil/tmux") }
        try expect(scan(f) == .none, "a tmux outside the package folders is not trusted")
        // Through the verifier: a session whose only client is the zshrc one is refused.
        let rig = Rig()
        for pid: Int32 in [5000, 5001] { rig.table.procs.removeValue(forKey: pid) }
        rig.table.add(300, ppid: 100, path: "/bin/zsh")
        rig.table.add(301, ppid: 300, path: tmuxX); rig.table.cdhashes[301] = hashH1
        rig.runner.clients = [TmuxClient(clientPid: 301, sessionID: "$1", sessionName: "sf_s1")]
        try expect(ask(rig, callerIn(paneA)).status == "not_shellbot_tab", "refused")
        try expect(rig.runner.ran.isEmpty, "and tmux was not started")
    }

    static func testTmuxDrift() throws {
        // The server runs another image than the clients, and sits in a package folder.
        let a = Rig()
        a.table.cdhashes[100] = hashH2
        let ra = ask(a, callerIn(paneA))
        try expect(!ra.ok && ra.status == "tmux_changed", "server on another image: \(ra.status)")
        try expect(a.runner.ran.isEmpty, "nothing was run")
        // ... or outside any package folder.
        let b = Rig()
        b.table.cdhashes[100] = hashH2
        let rb = ask(b, callerIn(paneA, serverPath: "/tmp/evil/tmux"))
        try expect(!rb.ok && rb.status == "not_shellbot_tmux", "server outside the package folders: \(rb.status)")
        try expect(b.runner.ran.isEmpty, "nothing was run")
        // Clients on two images.
        let c = Rig()
        c.table.cdhashes[5001] = hashH2
        try expect(ask(c, callerIn(paneA)).status == "tmux_changed", "two images among the clients")
        try expect(c.runner.ran.isEmpty, "nothing was run")
        // The file on disk is not the pinned image any more.
        let d = Rig()
        d.runner.fileHash[tmuxX] = hashH2
        let rd = ask(d, callerIn(paneA))
        try expect(rd.status == "tmux_changed" && d.services.presented.isEmpty, "file changed: \(rd.status)")
        // No trusted client at all.
        let e = Rig()
        e.table.dynamicFails = [77]
        try expect(ask(e, callerIn(paneA)).status == "not_shellbot_tab", "no trusted client")
        // Every refusal above says what to do.
        try expect(ra.error?.contains("restart ShellBot") == true, "the person-facing sentence")
        // And an apps call on a live session fails closed the same way.
        let f = Rig()
        guard f.grant(callerIn(paneA)) != nil else { throw TestFailure(message: "no session") }
        f.table.cdhashes[100] = hashH2
        f.clock.t += 6
        let rf = f.broker.handle(line: req("apps"), caller: callerIn(paneA))
        try expect(!rf.ok && rf.status == "tmux_changed", "apps after the server changed: \(rf.status)")
    }

    static func testUpgradeRefusedUntilRestart() throws {
        let rig = Rig()
        // brew upgrade: the file on disk is the new image, everything running is still the old one.
        rig.runner.fileHash[tmuxX] = hashH2
        let before = ask(rig, callerIn(paneA))
        try expect(!before.ok && before.status == "tmux_changed", "before the restart: \(before.status)")
        try expect(before.error?.contains("restart ShellBot") == true && before.error?.contains("tmux was updated") == true, "the helper says to restart: \(before.error ?? "-")")
        try expect(rig.runner.ran.allSatisfy { $0.pin == hashH1 }, "it was pinned to what is running")
        try expect(rig.services.presented.isEmpty, "no panel")
        // After the restart: the clients and the server run the new image, and so does the file.
        for pid: Int32 in [100, 5000, 5001] { rig.table.cdhashes[pid] = hashH2 }
        let after = ask(rig, callerIn(paneA))
        try expect(after.ok && after.status == "waiting_for_person", "after the restart: \(after.status)")
        try expect(rig.runner.ran.last?.pin == hashH2, "now pinned to the new image")
    }

    static func tempTmuxDir(_ label: String) -> String {
        let dir = Paths.tmuxDirs[0] + label + "-" + UUID().uuidString.prefix(8)
        _ = Paths.makeDirs(dir)
        return dir
    }

    static func selfPath() -> String {
        var buf = [CChar](repeating: 0, count: Int(PATH_MAX))
        var size = UInt32(PATH_MAX)
        _ = _NSGetExecutablePath(&buf, &size)
        return canonicalPath(String(cString: buf))
    }

    /// A trusted-looking world whose only tmux client runs `path` on the pinned image `hash`.
    static func rigWithTmux(at path: String, hash: String) -> (TabVerifier, FakeTable) {
        let t = tabWorld()
        for pid: Int32 in [100, 5000, 5001] { t.procs[pid] = ProcInfo(pid: pid, ppid: t.procs[pid]!.ppid, start: t.procs[pid]!.start, path: path); t.cdhashes[pid] = hash }
        let peer = FakePeer()
        return (TabVerifier(table: t, runner: SystemTmuxRunner(), peer: peer), t)
    }

    static func testFakeScriptNeverRun() throws {
        let dir = tempTmuxDir("fake-script")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let script = dir + "/tmux"
        let marker = dir + "/ran-marker"
        try "#!/bin/sh\ntouch '\(marker)'\necho '1\t$1\tsf_s1\t%0'\n".write(toFile: script, atomically: true, encoding: .utf8)
        chmod(script, 0o755)
        // The runner itself: a script is not the pinned image.
        let direct = SystemTmuxRunner().run(path: script, cdhash: hashH1, arguments: ["list-panes"])
        try expect(direct == .changed, "runner: \(direct)")
        try expect(!FileManager.default.fileExists(atPath: marker), "the fake script ran (runner)")
        // Through the verifier, with the script standing in as "the clients' tmux".
        let (verifier, _) = rigWithTmux(at: script, hash: hashH1)
        let r = verifier.verify(callerIn(paneA, serverPath: script), fresh: true)
        try expect(r == .tmuxChanged, "verifier: \(r)")
        try expect(!FileManager.default.fileExists(atPath: marker), "the fake script ran (verifier)")
    }

    /// Makes an ad-hoc signed copy of this very executable under `dir`, named tmux. When it is run it
    /// only writes a marker next to itself (see fakeTmuxMode), so running it by mistake is visible.
    static func makeFakeBinary(in dir: String) throws -> String {
        let copy = dir + "/tmux"
        try FileManager.default.copyItem(atPath: selfPath(), toPath: copy)
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/codesign")
        p.arguments = ["-s", "-", "-f", copy]
        p.standardError = FileHandle.nullDevice
        p.standardOutput = FileHandle.nullDevice
        try p.run()
        p.waitUntilExit()
        try expect(p.terminationStatus == 0, "codesign of the fake binary failed")
        return copy
    }

    static func fakeTmuxMode() -> Int32? {
        var buf = [CChar](repeating: 0, count: Int(PATH_MAX))
        var size = UInt32(PATH_MAX)
        guard _NSGetExecutablePath(&buf, &size) == 0 else { return nil }
        let exe = String(cString: buf)
        guard (exe as NSString).lastPathComponent == "tmux" else { return nil }
        let dir = (exe as NSString).deletingLastPathComponent
        FileManager.default.createFile(atPath: dir + "/ran-marker", contents: Data("ran".utf8))
        let label = (dir as NSString).lastPathComponent
        if label.hasPrefix("hang") { sleep(30); return 0 }
        // Hands over to env(1), which prints the environment this process was started with (execv keeps it).
        // Lists the descriptors that are open in this process (0..255), to see what a spawn passed on.
        if label.hasPrefix("fdlist") {
            print((0..<256).filter { fcntl(Int32($0), F_GETFD) != -1 }.map(String.init).joined(separator: " "))
            return 0
        }
        if label.hasPrefix("envdump") { execv("/usr/bin/env", [strdup("env"), nil]); return 1 }
        print("\(getpid()) \(responsiblePid(getpid())) \(getppid())")
        return 0
    }

    static func testFakeBinaryNeverRun() throws {
        let dir = tempTmuxDir("fake-binary")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let fake = try makeFakeBinary(in: dir)
        let marker = dir + "/ran-marker"
        // Pinned to an image that is not this binary: refused, never started.
        let direct = SystemTmuxRunner().run(path: fake, cdhash: hashH1, arguments: ["list-panes"])
        try expect(direct == .changed, "runner: \(direct)")
        try expect(!FileManager.default.fileExists(atPath: marker), "the fake binary ran (runner)")
        let (verifier, _) = rigWithTmux(at: fake, hash: hashH1)
        let r = verifier.verify(callerIn(paneA, serverPath: fake), fresh: true)
        try expect(r == .tmuxChanged, "verifier: \(r)")
        try expect(!FileManager.default.fileExists(atPath: marker), "the fake binary ran (verifier)")
        // The same binary, when it IS the pinned image: started suspended, checked, resumed, and on its own account.
        guard let own = CodeCheck.fileCDHash(path: fake) else { throw TestFailure(message: "no cdhash for the copy") }
        let good = SystemTmuxRunner().run(path: fake, cdhash: own, arguments: ["list-panes"])
        guard case .output(let text) = good else { throw TestFailure(message: "pinned run: \(good)") }
        try expect(FileManager.default.fileExists(atPath: marker), "the pinned image should have run")
        let f = text.split(whereSeparator: { $0 == " " || $0 == "\n" }).compactMap { Int32($0) }
        try expect(f.count == 3 && f[2] == getpid(), "its parent is the helper (\(getpid())): \(text)")
        try expect(f[1] == f[0] && f[1] != getpid(), "its responsibility is disclaimed (filed under itself): \(text)")
    }

    static func testRunnerTimesOut() throws {
        let dir = tempTmuxDir("hang")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let fake = try makeFakeBinary(in: dir)
        guard let own = CodeCheck.fileCDHash(path: fake) else { throw TestFailure(message: "no cdhash") }
        let start = Date()
        let r = SystemTmuxRunner().run(path: fake, cdhash: own, arguments: [])
        try expect(r == .failed, "a hanging tmux is a failure: \(r)")
        try expect(Date().timeIntervalSince(start) < 4.5, "it gave up after about 2 s")
    }

    static func testRunnerEnvironment() throws {
        let dir = tempTmuxDir("envdump")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let fake = try makeFakeBinary(in: dir)
        guard let own = CodeCheck.fileCDHash(path: fake) else { throw TestFailure(message: "no cdhash") }
        let r = SystemTmuxRunner().run(path: fake, cdhash: own, arguments: [])
        guard case .output(let text) = r else { throw TestFailure(message: "env run: \(r)") }
        // Foundation in the child adds __CF_USER_TEXT_ENCODING to its own environment at startup; ignore that one.
        let lines = Set(text.split(separator: "\n").map(String.init).filter { !$0.hasPrefix("__CF_USER_TEXT_ENCODING=") })
        try expect(lines == ["PATH=/usr/bin:/bin", "LANG=en_US.UTF-8"], "the child's whole environment: \(lines)")
    }

    static func testPeerProbe() throws {
        let dir = Paths.base + "/p"
        _ = Paths.makeDirs(dir)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/s"
        unlink(path)
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        try expect(bytes.count <= MemoryLayout.size(ofValue: addr.sun_path), "test socket path too long")
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in for (i, b) in bytes.enumerated() { raw[i] = UInt8(bitPattern: b) } }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        defer { close(fd) }
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let bound = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, len) } }
        try expect(bound == 0 && listen(fd, 4) == 0, "could not listen")
        try expect(SystemSocketPeerProbe().peerPid(ofSocket: path) == getpid(), "the listener's pid is the peer")
        try expect(SystemSocketPeerProbe().peerPid(ofSocket: dir + "/missing") == nil, "no socket, no pid")
    }

    // MARK: C2

    static func testStrictAIKind() throws {
        let t = fakeTabTable()
        let c = CallerIdentifier.identify(peerPid: 400, table: t)
        try expect(c.ai == .claude && c.verified, "plain world")
        try expect(t.strictCalls.contains { $0.pid == 300 && $0.requirement == "anchor apple generic and certificate leaf[subject.OU] = \"Q6L2SF6YDW\"" },
                   "the check is a strict dynamic one with the team's anchor requirement")
        // The file at the path says Team ID, the running image does not (swapped file): unknown.
        let swapped = fakeTabTable()
        swapped.dynamicFails = [300]
        try expect(CallerIdentifier.identify(peerPid: 400, table: swapped).ai == .unknown, "a failed dynamic check is unknown even if the static info says otherwise")
        // The team shown is the checked one.
        try expect(c.aiTeamID == "Q6L2SF6YDW", "team for display after the check")
        let bad = fakeTabTable(team: .team("ZZZZZZZZZZ"))
        let b = CallerIdentifier.identify(peerPid: 400, table: bad)
        try expect(b.ai == .unknown && b.aiTeamID == nil, "no team is shown for a program that failed")
    }

    static func testRealStrictCheck() throws {
        let table = SystemProcessTable()
        let me = getpid()
        guard let own = table.runningCDHash(me) else { throw TestFailure(message: "no running cdhash for the helper itself") }
        try expect(own.count == 40, "cdhash \(own)")
        try expect(table.strictCheck(me, requirement: CodeCheck.cdhashRequirement(own)), "its own cdhash must pass")
        try expect(!table.strictCheck(me, requirement: CodeCheck.cdhashRequirement(String(repeating: "0", count: 40))), "a wrong cdhash must fail")
        try expect(!table.strictCheck(me, requirement: CodeCheck.teamRequirement("ZZZZZZZZZZ")), "an ad-hoc binary has no team")
        try expect(!table.strictCheck(me, requirement: "this is not a requirement"), "a bad requirement is a no")
        try expect(!table.strictCheck(999_999, requirement: CodeCheck.cdhashRequirement(own)), "no such process is a no")
        try expect(table.allPids().contains(me), "the pid list holds this process")
        try expect(table.info(me)?.path.isEmpty == false, "path of this process")
    }

    // MARK: C4

    static let lockedScreen: [WindowInfo] = [
        WindowInfo(ownerPid: 607, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 956)),          // Window Server
        WindowInfo(ownerPid: 611, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 956)),          // loginwindow
        WindowInfo(ownerPid: 611, alpha: 1, bounds: CGRect(x: -15000, y: -15000, width: 30000, height: 30000)),
        WindowInfo(ownerPid: 607, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 33)),           // menu bar only
    ]

    static func testOcclusion() throws {
        let mid = CGRect(x: 600, y: 400, width: 80, height: 24)
        try expect(PanelOcclusion.blocked(windows: lockedScreen, control: mid, ownPid: 4242), "full-screen windows over the control block it")
        try expect(PanelOcclusion.blocked(windows: [lockedScreen[0]], control: mid, ownPid: 4242), "Window Server full screen")
        try expect(PanelOcclusion.blocked(windows: [lockedScreen[2]], control: mid, ownPid: 4242), "the huge loginwindow layer")
        let menuBar = [lockedScreen[3]]
        try expect(!PanelOcclusion.blocked(windows: menuBar, control: mid, ownPid: 4242), "the menu bar does not cover a mid-screen control")
        try expect(PanelOcclusion.blocked(windows: menuBar, control: CGRect(x: 100, y: 10, width: 80, height: 24), ownPid: 4242), "but it covers a control under it")
        try expect(!PanelOcclusion.blocked(windows: lockedScreen.map { WindowInfo(ownerPid: $0.ownerPid, alpha: 0, bounds: $0.bounds) }, control: mid, ownPid: 4242),
                   "a window with alpha 0 does not block")
        try expect(PanelOcclusion.blocked(windows: lockedScreen, control: mid, ownPid: 611), "another program's window blocks")
        // macOS 26+: Notification Center and the Dock keep a see-through window over a whole screen; it is not a cover
        let nc = "/System/Library/CoreServices/NotificationCenter.app/Contents/MacOS/NotificationCenter"
        let dock = "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"
        let screens = [CGRect(x: 0, y: 0, width: 2560, height: 1440), CGRect(x: 1090, y: 1440, width: 1470, height: 956)]
        try expect(PanelOcclusion.isSystemScreenLayer(ownerPath: nc, bounds: screens[0], screens: screens), "Notification Center over the main screen")
        try expect(PanelOcclusion.isSystemScreenLayer(ownerPath: dock, bounds: screens[1], screens: screens), "the Dock over its screen")
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: nc, bounds: CGRect(x: 2160, y: 40, width: 380, height: 90), screens: screens),
                   "a notification banner is still a cover")
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: "/Applications/Evil.app/Contents/MacOS/NotificationCenter", bounds: screens[0], screens: screens),
                   "another program named like it is still a cover")
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: "/System/Library/PrivateFrameworks/SkyLight.framework/Resources/WindowServer", bounds: screens[0], screens: screens),
                   "Window Server over a whole screen (the locked screen) is still a cover")
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: "/System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow", bounds: screens[0], screens: screens),
                   "loginwindow over a whole screen (the locked screen) is still a cover")
        let ncLayer = WindowInfo(ownerPid: 1079, alpha: 1, bounds: screens[0], systemScreenLayer: true)
        try expect(!PanelOcclusion.blocked(windows: [ncLayer], control: mid, ownPid: 4242), "the panel under Notification Center's layer can be clicked")
        try expect(PanelOcclusion.blocked(windows: [ncLayer, lockedScreen[0]], control: mid, ownPid: 4242), "…but not when the screen is locked too")
        // an ordinary app's see-through window over the whole screen (alpha 1 or nearly 0) is still a cover
        let app = "/Applications/Overlay.app/Contents/MacOS/Overlay"
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: app, bounds: screens[0], screens: screens), "an app's window over a whole screen is not exempt")
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: "", bounds: screens[0], screens: screens), "an owner whose path cannot be read is not exempt")
        for a in [1.0, 0.01] {
            let w = WindowInfo(ownerPid: 5150, alpha: a, bounds: screens[0],
                               systemScreenLayer: PanelOcclusion.isSystemScreenLayer(ownerPath: app, bounds: screens[0], screens: screens))
            try expect(PanelOcclusion.blocked(windows: [w], control: mid, ownPid: 4242), "an app's whole-screen window (alpha \(a)) blocks")
        }
        try expect(!PanelOcclusion.isSystemScreenLayer(ownerPath: nc, bounds: CGRect(x: 0, y: 0, width: 2560, height: 1400), screens: screens),
                   "Notification Center's window a little smaller than the screen is a cover")
        let own = lockedScreen.map { WindowInfo(ownerPid: 4242, alpha: $0.alpha, bounds: $0.bounds) }
        try expect(!PanelOcclusion.blocked(windows: own, control: mid, ownPid: 4242), "the helper's own windows do not block")
        try expect(!PanelOcclusion.blocked(windows: [], control: mid, ownPid: 4242), "nothing above the panel")
        // A window that only touches the control's edge does not cover it.
        try expect(!PanelOcclusion.blocked(windows: [WindowInfo(ownerPid: 1, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 1470, height: 400))], control: mid, ownPid: 4242), "touching edge")
        try expect(PanelOcclusion.blocked(windows: [WindowInfo(ownerPid: 1, alpha: 0.01, bounds: CGRect(x: 650, y: 410, width: 5, height: 5))], control: mid, ownPid: 4242), "a faint small window over a corner still blocks")
        // AppKit (origin bottom left) to Core Graphics (origin top left).
        let cg = PanelOcclusion.toCoreGraphics(appKitRect: CGRect(x: 600, y: 532, width: 80, height: 24), primaryHeight: 956)
        try expect(cg == mid, "AppKit to CG: \(cg)")
        let bottom = PanelOcclusion.toCoreGraphics(appKitRect: CGRect(x: 0, y: 0, width: 100, height: 30), primaryHeight: 956)
        try expect(bottom == CGRect(x: 0, y: 926, width: 100, height: 30), "bottom of the screen: \(bottom)")
        let top = PanelOcclusion.toCoreGraphics(appKitRect: CGRect(x: 10, y: 926, width: 100, height: 30), primaryHeight: 956)
        try expect(top == CGRect(x: 10, y: 0, width: 100, height: 30), "top of the screen: \(top)")
        // The rect that matters is the whole panel frame: a window over any part of it blocks.
        let panelFrame = PanelOcclusion.toCoreGraphics(appKitRect: CGRect(x: 465, y: 336, width: 540, height: 420), primaryHeight: 956)
        try expect(panelFrame == CGRect(x: 465, y: 200, width: 540, height: 420), "panel frame in CG: \(panelFrame)")
        let titleOnly = WindowInfo(ownerPid: 9, alpha: 1, bounds: CGRect(x: 500, y: 190, width: 100, height: 30))
        try expect(PanelOcclusion.blocked(windows: [titleOnly], control: panelFrame, ownPid: 4242), "a window over the title bar blocks the panel")
        let beside = WindowInfo(ownerPid: 9, alpha: 1, bounds: CGRect(x: 1005, y: 200, width: 100, height: 420))
        try expect(!PanelOcclusion.blocked(windows: [beside], control: panelFrame, ownPid: 4242), "a window next to the panel does not")
        try expect(PanelOcclusion.blocked(windows: lockedScreen, control: panelFrame, ownPid: 4242), "the full-screen layers block the whole panel")
        try expect(!PanelOcclusion.blocked(windows: menuBar, control: panelFrame, ownPid: 4242), "the menu bar does not touch a panel in the middle")
        // A control right under the menu bar is covered by the menu-bar window only when they overlap.
        try expect(!PanelOcclusion.blocked(windows: menuBar, control: CGRect(x: 100, y: 33, width: 80, height: 24), ownPid: 4242), "just below the menu bar")
    }


    // MARK: C4 again: the whole panel, over time

    static let panelCG = CGRect(x: 465, y: 200, width: 540, height: 420)
    static let allowCG = CGRect(x: 900, y: 580, width: 80, height: 24)

    /// Feeds the gate 25 samples a second from `from` to `to`.
    static func feed(_ gate: inout CoverGate, from: TimeInterval, to: TimeInterval, covered: Bool) {
        var t = from
        while t < to - 0.0001 { gate.sample(at: t, covered: covered); t += 0.04 }
    }

    static func testCoverOverFactsBlocksAllow() throws {
        // A window over the facts area only; the buttons are free.
        let facts = WindowInfo(ownerPid: 9, alpha: 1, bounds: CGRect(x: 470, y: 250, width: 530, height: 140))
        try expect(!PanelOcclusion.blocked(windows: [facts], control: allowCG, ownPid: 4242), "the old per-control check would have let it pass")
        let whole = PanelOcclusion.blocked(windows: [facts], control: panelCG, ownPid: 4242)
        try expect(whole, "the whole-panel check sees it")
        var gate = CoverGate(shownAt: 0)
        feed(&gate, from: 0, to: 3, covered: false)
        try expect(gate.isClean(at: 3), "clean so far, Allow is on")
        feed(&gate, from: 3, to: 4, covered: whole)
        try expect(!gate.isClean(at: 4), "Allow is off while the facts are covered")
        gate.mouseDown(at: 4, covered: whole)
        try expect(gate.mouseUp(at: 4.1, covered: whole) == .reject(reason: "covered_before_down"), "a press while covered is refused")
        // Still refused once the cover goes, until a clean second has passed.
        feed(&gate, from: 4.1, to: 4.5, covered: false)
        gate.mouseDown(at: 4.5, covered: false)
        try expect(gate.mouseUp(at: 4.6, covered: false) == .reject(reason: "covered_before_down"), "too soon after the cover")
    }

    static func testCoverRemovedBetweenDownAndUp() throws {
        // (a) a click-through cover is up at the down and gone at the up.
        var a = CoverGate(shownAt: 0)
        feed(&a, from: 0, to: 5, covered: false)
        feed(&a, from: 5, to: 5.3, covered: true)
        a.mouseDown(at: 5.3, covered: true)
        feed(&a, from: 5.3, to: 5.45, covered: true)
        a.sample(at: 5.45, covered: false)
        try expect(a.mouseUp(at: 5.5, covered: false) == .reject(reason: "covered_before_down"), "cover removed between down and up: \(a)")
        // (b) clean at the down, a cover slides in and is gone again at the up.
        var b = CoverGate(shownAt: 0)
        feed(&b, from: 0, to: 5, covered: false)
        b.mouseDown(at: 5, covered: false)
        feed(&b, from: 5, to: 5.12, covered: false)
        feed(&b, from: 5.12, to: 5.24, covered: true)
        feed(&b, from: 5.24, to: 5.4, covered: false)
        try expect(b.mouseUp(at: 5.4, covered: false) == .reject(reason: "covered_during_press"), "a cover only during the press")
        // (c) clean until the up, covered exactly at the up.
        var c = CoverGate(shownAt: 0)
        feed(&c, from: 0, to: 5, covered: false)
        c.mouseDown(at: 5, covered: false)
        try expect(c.mouseUp(at: 5.1, covered: true) == .reject(reason: "covered_at_up"), "covered at the up")
        // (d) an action with no mouse down (a synthetic press) is never accepted.
        var d = CoverGate(shownAt: 0)
        feed(&d, from: 0, to: 5, covered: false)
        try expect(d.mouseUp(at: 5, covered: false) == .reject(reason: "no_mouse_down"), "no down, no click")
        // A press is judged once: the next one starts fresh.
        var e = CoverGate(shownAt: 0)
        feed(&e, from: 0, to: 5, covered: false)
        e.mouseDown(at: 5, covered: false)
        _ = e.mouseUp(at: 5.1, covered: true)
        feed(&e, from: 5.1, to: 7, covered: false)
        e.mouseDown(at: 7, covered: false)
        try expect(e.mouseUp(at: 7.1, covered: false) == .accept, "after a refused press and a clean second, the next press counts")
    }

    static func testClickTooSoonAfterCover() throws {
        var g = CoverGate(shownAt: 0)
        feed(&g, from: 0, to: 2, covered: false)
        feed(&g, from: 2, to: 2.4, covered: true)          // last covered sample at 2.36
        feed(&g, from: 2.4, to: 3.2, covered: false)
        try expect(!g.isClean(at: 3.2), "0.84 s after the cover: Allow is still grey")
        g.mouseDown(at: 3.2, covered: false)
        try expect(g.mouseUp(at: 3.3, covered: false) == .reject(reason: "covered_before_down"), "a click under a second after the cover is rejected")
        feed(&g, from: 3.3, to: 3.5, covered: false)
        try expect(g.isClean(at: 3.5), "a second after the last covered sample: Allow is on again")
        // The panel's own first second counts the same way.
        var fresh = CoverGate(shownAt: 10)
        feed(&fresh, from: 10, to: 10.6, covered: false)
        fresh.mouseDown(at: 10.6, covered: false)
        try expect(fresh.mouseUp(at: 10.7, covered: false) == .reject(reason: "covered_before_down"), "under a second after the panel appeared")
        // Deny is the safe answer: no waiting second, but never while covered.
        var deny = CoverGate(shownAt: 10)
        feed(&deny, from: 10, to: 10.6, covered: false)
        deny.mouseDown(at: 10.6, covered: false, cleanFor: 0)
        try expect(deny.mouseUp(at: 10.7, covered: false) == .accept, "Deny does not wait")
        deny.mouseDown(at: 10.8, covered: true, cleanFor: 0)
        try expect(deny.mouseUp(at: 10.9, covered: false) == .reject(reason: "covered_before_down"), "Deny is refused while covered")
    }

    static func testCleanPressAccepted() throws {
        var g = CoverGate(shownAt: 0)
        feed(&g, from: 0, to: 1.5, covered: false)
        try expect(g.isClean(at: 1.5), "Allow is on a second and a half after showing")
        g.mouseDown(at: 1.5, covered: false)
        feed(&g, from: 1.5, to: 1.62, covered: false)
        try expect(g.mouseUp(at: 1.62, covered: false) == .accept, "a clean press is accepted")
        // Allow stays off while covered, comes back one second after the last covered sample.
        var h = CoverGate(shownAt: 0)
        feed(&h, from: 0, to: 3, covered: false)
        feed(&h, from: 3, to: 3.2, covered: true)
        try expect(!h.isClean(at: 3.2), "off while covered")
        feed(&h, from: 3.2, to: 4.3, covered: false)
        try expect(h.isClean(at: 4.3), "on again")
    }


    // MARK: N5

    static func testSpawnedChildHasNoExtraDescriptors() throws {
        let dir = tempTmuxDir("fdlist")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let fake = try makeFakeBinary(in: dir)
        guard let own = CodeCheck.fileCDHash(path: fake) else { throw TestFailure(message: "no cdhash") }
        // A descriptor of the helper's that is not close-on-exec: without CLOEXEC_DEFAULT the child would hold it.
        let extra = open("/dev/null", O_RDONLY)
        defer { close(extra) }
        try expect(extra > 2 && (fcntl(extra, F_GETFD) & FD_CLOEXEC) == 0, "the test needs an inheritable descriptor above 2")
        guard case .output(let text) = SystemTmuxRunner().run(path: fake, cdhash: own, arguments: []) else {
            throw TestFailure(message: "the fd-listing run failed")
        }
        let fds = text.split(whereSeparator: { $0 == " " || $0 == "\n" }).compactMap { Int32($0) }
        try expect(fds == [0, 1, 2], "the child sees exactly stdin, stdout and stderr: \(fds)")
    }

    static func testPeerProbeGivesUpOnAFullBacklog() throws {
        let dir = Paths.base + "/q"       // short: a unix socket path holds about 100 bytes
        _ = Paths.makeDirs(dir)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/s"
        unlink(path)
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        try expect(bytes.count <= MemoryLayout.size(ofValue: addr.sun_path), "test socket path too long")
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in for (i, b) in bytes.enumerated() { raw[i] = UInt8(bitPattern: b) } }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        defer { close(fd) }
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let bound = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, len) } }
        try expect(bound == 0 && listen(fd, 1) == 0, "could not listen")
        // Fill the queue; nobody ever calls accept.
        var fillers: [Int32] = []
        defer { for f in fillers { close(f) } }
        for _ in 0..<8 {
            let c = socket(AF_UNIX, SOCK_STREAM, 0)
            _ = fcntl(c, F_SETFL, fcntl(c, F_GETFL) | O_NONBLOCK)
            _ = withUnsafePointer(to: &addr) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(c, $0, len) } }
            fillers.append(c)
        }
        let start = Date()
        let r = SystemSocketPeerProbe().peerPid(ofSocket: path)
        let took = Date().timeIntervalSince(start)
        try expect(took < 1.5, "the probe returned after \(took) s")
        try expect(r == nil, "a listener that never accepts gives no answer: \(String(describing: r))")
    }

    // MARK: N0

    static func testRepeatedClientPidRefused() throws {
        let rig = Rig()
        rig.runner.clients = [TmuxClient(clientPid: 5000, sessionID: "$1", sessionName: "sf_s1"),
                              TmuxClient(clientPid: 5000, sessionID: "$9", sessionName: "sf_s999"),
                              TmuxClient(clientPid: 5001, sessionID: "$2", sessionName: "sf_s2")]
        let dir = testDir("repeat")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let logged = Rig(log: AuditLog(dir: dir))
        logged.runner.clients = rig.runner.clients
        for r in [rig, logged] {
            let reply = ask(r, callerIn(paneA))
            try expect(!reply.ok && reply.status == "not_shellbot_tab", "a repeated trusted pid: \(reply.status)")
            try expect(r.services.presented.isEmpty, "no panel")
        }
        // Fail closed: one repeated trusted pid in the list means tmux's list is not believed for any session.
        try expect(ask(rig, callerIn(paneB)).status == "not_shellbot_tab", "every session is refused while the list repeats a trusted pid")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8)
        try expect(text.contains("refused:client_pid_repeated") && !text.contains("refused:not_shellbot_tab"), "log decision: \(text)")
        // The same for a live session: apps() ends it.
        let live = Rig()
        guard live.grant(callerIn(paneA)) != nil else { throw TestFailure(message: "no session") }
        live.runner.clients = rig.runner.clients
        live.clock.t += 6
        let a = live.broker.handle(line: req("apps"), caller: callerIn(paneA))
        try expect(!a.ok && a.status == "not_shellbot_tab" && live.policy.session(for: paneA) == nil, "apps: \(a.status)")
    }

    static func testClientMustBeConnectedToServer() throws {
        // tmux lists a trusted pid for the session, but the process table says that client talks to another server.
        let other = Rig()
        other.table.unixSocks[5000] = [UnixSocket(pcb: 8001, connPcb: 7777, path: "")]
        try expect(ask(other, callerIn(paneA)).status == "not_shellbot_tab", "connected to another server")
        let none = Rig()
        none.table.unixSocks[5000] = []
        try expect(ask(none, callerIn(paneA)).status == "not_shellbot_tab", "no unix socket at all")
        let unconnected = Rig()
        unconnected.table.unixSocks[5000] = [UnixSocket(pcb: 8001, connPcb: 0, path: "")]
        try expect(ask(unconnected, callerIn(paneA)).status == "not_shellbot_tab", "a socket connected to nothing")
        // The cross pair: client 5000 sits on the session of client 5001's connection.
        let cross = Rig()
        cross.table.unixSocks[5000] = [UnixSocket(pcb: 8001, connPcb: 9002, path: "")]
        cross.table.unixSocks[100] = [UnixSocket(pcb: 9002, connPcb: 8001, path: "")]
        try expect(ask(cross, callerIn(paneA)).status == "waiting_for_person", "any of the server's sockets counts: it is the server's")
        let ok = Rig()
        try expect(ask(ok, callerIn(paneA)).status == "waiting_for_person", "the real pairing passes")
        // A second, untrusted client connected to the server does not help a session with no trusted one.
        let help = Rig()
        help.runner.clients = [TmuxClient(clientPid: 7000, sessionID: "$1", sessionName: "sf_s1")]
        help.table.add(7000, ppid: 1, path: tmuxX)
        help.table.unixSocks[7000] = [UnixSocket(pcb: 8100, connPcb: 9001, path: "")]
        try expect(ask(help, callerIn(paneA)).status == "not_shellbot_tab", "an untrusted client that is connected is still not trusted")
    }

    static func testRealUnixSocketPairing() throws {
        var pair: [Int32] = [0, 0]
        try expect(socketpair(AF_UNIX, SOCK_STREAM, 0, &pair) == 0, "socketpair")
        defer { close(pair[0]); close(pair[1]) }
        let socks = SystemProcessTable().unixSockets(getpid())
        let paired = socks.contains { a in a.pcb != 0 && a.connPcb != 0 && socks.contains { $0.pcb == a.connPcb && $0.connPcb == a.pcb } }
        try expect(paired, "the two ends of a connection point at each other: \(socks.count) sockets")
    }

    // MARK: R3

    static func testTmuxChangeShownAndRecorded() throws {
        let rig = Rig()
        func facts(_ lang: [String]? = nil) -> [PanelLine] { rig.services.presented.last?.model.factEntries ?? [] }
        try expect(rig.trust.read() == nil, "nothing stored yet")
        _ = ask(rig, callerIn(paneA))
        let first = facts().filter { $0.warn }.map { $0.text }
        try expect(first.contains { $0.contains("First use of this tmux") && $0.contains(String(hashH1.prefix(12))) }, "first use: \(first)")
        rig.services.results[rig.services.presented.last!.id]?(.allow(foreground: false))
        try expect(rig.trust.read() == hashH1, "an approval stores the cdhash")
        let mode = (try? FileManager.default.attributesOfItem(atPath: rig.trust.path)[.posixPermissions] as? Int) ?? 0
        try expect(mode == 0o600, "mode \(String(mode, radix: 8))")
        // Same tmux next time: no extra line.
        rig.clock.t += 301
        _ = ask(rig, callerIn(paneB))
        try expect(!facts().contains { $0.text.contains("tmux") }, "same tmux: no line: \(facts().map { $0.text })")
        rig.services.results[rig.services.presented.last!.id]?(.allow(foreground: false))
        // The tmux was replaced (server and clients now run H2; nothing else changed).
        for pid: Int32 in [100, 5000, 5001] { rig.table.cdhashes[pid] = hashH2 }
        rig.clock.t += 301
        rig.services.langs = ["en-US"]
        _ = ask(rig, callerIn(paneA))
        let changed = facts().filter { $0.warn }.map { $0.text }
        try expect(changed.contains { $0.contains(String(hashH1.prefix(12))) && $0.contains(String(hashH2.prefix(12))) && $0.contains("replaced") }, "changed: \(changed)")
        // A denial leaves the store alone.
        rig.services.results[rig.services.presented.last!.id]?(.deny)
        try expect(rig.trust.read() == hashH1, "a denial does not write")
        // So does a panel that is closed without an answer.
        rig.clock.t += 1900
        let id = { () -> String in _ = ask(rig, callerIn(paneB)); return rig.services.presented.last!.id }()
        rig.services.results[id]?(.deny)
        try expect(rig.trust.read() == hashH1, "still the old one")
        rig.clock.t += 1900
        // Both languages.
        rig.services.langs = ["zh-Hant-TW"]
        _ = ask(rig, callerIn(paneA))
        let zh = facts().filter { $0.warn }.map { $0.text }
        try expect(zh.contains { $0.contains("tmux 換過了") && $0.contains(String(hashH2.prefix(12))) }, "zh: \(zh)")
        rig.services.results[rig.services.presented.last!.id]?(.allow(foreground: false))
        try expect(rig.trust.read() == hashH2, "the new one is stored on approval")
        let fresh = Rig()
        fresh.services.langs = ["zh-Hant-TW"]
        _ = ask(fresh, callerIn(paneA))
        try expect(fresh.services.presented.last?.model.factEntries.contains { $0.text.contains("第一次使用這個 tmux") } == true, "zh first use")
    }

    static func testTmuxCDHashIsLogged() throws {
        let dir = testDir("tmuxlog")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        _ = ask(rig, callerIn(paneA))
        rig.services.results[rig.services.presented.last!.id]?(.deny)
        _ = ask(rig, callerIn(paneA))            // refused by the cooldown, after the tab check
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let lines = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8).split(separator: "\n").compactMap {
            try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
        }
        let requests = lines.filter { $0["tool"] as? String == "session_request" }
        try expect(requests.count == 2, "two session_request lines: \(requests.count)")
        try expect(requests.allSatisfy { $0["tmux"] as? String == String(hashH1.prefix(12)) }, "every one carries tmux=<12>: \(requests.map { String(describing: $0["tmux"]) })")
        try expect(lines.contains { $0["decision"] as? String == "denied" && $0["tmux"] as? String == String(hashH1.prefix(12)) }, "the panel line too")
        try expect(ChainCheck.firstBreak(lines: try String(contentsOfFile: dir + "/" + files[0], encoding: .utf8).split(separator: "\n").map(String.init)) == nil, "the chain still holds")
    }

    // MARK: bookkeeping

    static func testOldBookkeepingIsPruned() throws {
        let clock = TestClock()
        let engine = PolicyEngine(now: { clock.now() })
        for i in 0..<6 {
            let pane = PaneIdentity(serverPid: 100, rootPid: 1000 + Int32(i), rootStart: 1)
            guard case .created(let a) = engine.requestSession(pane: pane, ai: .claude, tmuxSession: "$\(i)", apps: ["x"], reason: "") else {
                throw TestFailure(message: "request \(i) refused")
            }
            engine.resolve(approvalId: a.id, outcome: i % 2 == 0 ? .deny : .allow(foreground: false))
            clock.t += 400
            if i % 3 == 2 { clock.t += 600 }
        }
        try expect(engine.trackedCount > 0, "something is tracked")
        clock.t += 3700
        _ = engine.tick()
        try expect(engine.trackedCount == 0, "everything older than an hour is gone: \(engine.trackedCount)")
        // A pane with a pending approval keeps its entries.
        let pane = PaneIdentity(serverPid: 100, rootPid: 2000, rootStart: 1)
        guard case .created = engine.requestSession(pane: pane, ai: .claude, tmuxSession: "$9", apps: ["x"], reason: "") else {
            throw TestFailure(message: "refused")
        }
        let before = engine.trackedCount
        clock.t += 100
        _ = engine.tick()
        try expect(engine.trackedCount == before, "recent entries stay")
    }

    // MARK: C5

    static func testNewWindowKeepsCooldown() throws {
        let rig = Rig()
        // A new tmux window in the same session: another pane, the same tmux session.
        rig.table.add(220, ppid: 100, path: "/bin/zsh")
        rig.runner.panes = (rig.runner.panes ?? []) + [TmuxPane(panePid: 220, sessionID: "$1", sessionName: "sf_s1", paneID: "%5")]
        let newWindow = PaneIdentity(serverPid: 100, rootPid: 220, rootStart: 7200)
        _ = rig.deny(callerIn(paneA))
        let r = ask(rig, callerIn(newWindow))
        try expect(!r.ok && r.status == "cooldown", "new window, same session: \(r.status)")
        let st = rig.broker.handle(line: req("status"), caller: callerIn(newWindow))
        let limit = st.result?["limit"] as? [String: Any]
        try expect(limit?["code"] as? String == "cooldown" && (limit?["seconds_left"] as? Int ?? 0) > 0, "status shows it: \(String(describing: limit))")
        // Another tmux session is not held back by it.
        let other = ask(rig, callerIn(paneB))
        try expect(other.status == "waiting_for_person", "another session: \(other.status)")
        rig.services.results[rig.services.presented.last!.id]?(.allow(foreground: false))
        rig.clock.t += 301
        try expect(ask(rig, callerIn(newWindow)).status == "waiting_for_person", "after 300 s")
    }

    static func testGlobalRateLimit() throws {
        let clock = TestClock()
        let engine = PolicyEngine(now: { clock.now() })
        func pane(_ i: Int32) -> PaneIdentity { PaneIdentity(serverPid: 100, rootPid: 1000 + i, rootStart: 1) }
        for i in 0..<10 {
            guard case .created(let a) = engine.requestSession(pane: pane(Int32(i)), ai: .claude, tmuxSession: "$\(i)", apps: ["x"], reason: "") else {
                throw TestFailure(message: "request \(i + 1) refused")
            }
            engine.resolve(approvalId: a.id, outcome: .allow(foreground: false))
            clock.t += 10
        }
        guard case .refused(let code, _) = engine.requestSession(pane: pane(50), ai: .claude, tmuxSession: "$50", apps: ["x"], reason: "") else {
            throw TestFailure(message: "the 11th request across panes must be refused")
        }
        try expect(code == "rate_limited", "global limit: \(code)")
        try expect(engine.activeLimit(for: pane(50))?.code == "rate_limited", "status sees it")
        clock.t += 3600 - 100 + 1
        if case .refused(let c, _) = engine.requestSession(pane: pane(51), ai: .claude, tmuxSession: "$51", apps: ["x"], reason: "") {
            throw TestFailure(message: "after the oldest is an hour old it should pass, got \(c)")
        }
    }

    static func testThreeDeniesLockOut() throws {
        let clock = TestClock()
        let engine = PolicyEngine(now: { clock.now() })
        func pane(_ i: Int32) -> PaneIdentity { PaneIdentity(serverPid: 100, rootPid: 1000 + i, rootStart: 1) }
        func ask(_ i: Int32) -> RequestOutcome {
            engine.requestSession(pane: pane(i), ai: .claude, tmuxSession: "$\(i)", apps: ["x"], reason: "")
        }
        for i in 0..<3 {
            guard case .created(let a) = ask(Int32(i)) else { throw TestFailure(message: "request \(i + 1) refused") }
            engine.resolve(approvalId: a.id, outcome: .deny)
            clock.t += 5
        }
        guard case .refused(let code, let message) = ask(10) else { throw TestFailure(message: "three denies in a row must lock everything") }
        try expect(code == "locked_out" && message.contains("locked"), "locked: \(code) \(message)")
        try expect(engine.activeLimit(for: pane(11))?.code == "locked_out", "status shows the lock for any pane")
        clock.t += 1790
        if case .created = ask(10) { throw TestFailure(message: "still locked at 29 minutes 50 seconds") }
        clock.t += 20
        guard case .created(let ok) = ask(10) else { throw TestFailure(message: "the lock lasts 30 minutes") }
        engine.resolve(approvalId: ok.id, outcome: .allow(foreground: false))
        // An approval between denies resets the count.
        let engine2 = PolicyEngine(now: { clock.now() })
        func ask2(_ i: Int32, _ outcome: PanelOutcome) -> RequestOutcome {
            let r = engine2.requestSession(pane: pane(i), ai: .claude, tmuxSession: "$\(i)", apps: ["x"], reason: "")
            if case .created(let a) = r { engine2.resolve(approvalId: a.id, outcome: outcome) }
            return r
        }
        _ = ask2(20, .deny); _ = ask2(21, .deny); _ = ask2(22, .allow(foreground: false)); _ = ask2(23, .deny)
        if case .refused(let c, _) = ask2(24, .deny) { throw TestFailure(message: "an approval resets the count, got \(c)") }
        // A request that times out is not a deny.
        let engine3 = PolicyEngine(now: { clock.now() })
        for i in 30..<34 {
            guard case .created = engine3.requestSession(pane: pane(Int32(i)), ai: .claude, tmuxSession: "$\(i)", apps: ["x"], reason: "") else {
                throw TestFailure(message: "an expired request must not count (\(i))")
            }
            clock.t += 301
            _ = engine3.tick()
        }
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
        // ... and the wait on it says who ended it: the AI itself, not the person
        let w = rig.broker.handle(line: req("wait", ["approval_id": pid]), caller: a)
        try expect(w.status == "expired" && w.result?["cancelled"] as? Bool == true && w.result?["stopped"] == nil && w.error?.contains("mac_stop") == true,
                   "a request the AI's own mac_stop ended: \(w.status) \(w.error ?? "")")
        // the same for a hand-over: not "the person finished and handed it back"
        for byAI in [true, false] {
            let r = Rig()
            guard r.grant(a) != nil else { throw TestFailure(message: "no session for a hand-over") }
            guard let h = r.broker.handle(line: req("ask_human", ["reason": "log in"]), caller: a).result?["handoff_id"] as? String else { throw TestFailure(message: "no hand-over") }
            if byAI { _ = r.broker.handle(line: req("stop"), caller: a) } else { r.services.results[h]?(.handBack) }
            let done = r.broker.handle(line: req("wait", ["handoff_id": h]), caller: a)
            try expect(byAI ? done.status == "expired" && done.result?["cancelled"] as? Bool == true : done.ok && done.status == "handed_back",
                       "a hand-over ended by \(byAI ? "mac_stop" : "the person"): \(done.status)")
        }
        // the session ended for another reason (the app came to the front, the tab is gone): nobody answered, and it was not the AI
        let r2 = Rig()
        guard let other = r2.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a).result?["approval_id"] as? String else { throw TestFailure(message: "no request") }
        r2.broker.endPane(paneA)
        let o = r2.broker.handle(line: req("wait", ["approval_id": other]), caller: a)
        try expect(o.status == "expired" && o.result?["cancelled"] as? Bool != true, "a request that ended with its session: \(o.status) \(String(describing: o.result))")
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
        // An answer in the window is a plain no, not a stop.
        let rigNo = Rig()
        let no = rigNo.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a).result?["approval_id"] as? String ?? ""
        rigNo.services.results[no]?(.deny)
        let said = rigNo.broker.handle(line: req("wait", ["approval_id": no]), caller: a)
        try expect(said.status == "denied" && said.result == nil && said.error?.contains("denied the request") == true, "Deny in the window: \(said.error ?? "")")
        // Sleep or lock: ends sessions but the person did not say no.
        let rig2 = Rig()
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 2") }
        rig2.broker.endAll(reason: "screen_locked", personDenied: false)
        try expect(rig2.policy.session(for: paneA) == nil, "lock ends the session")
        try expect(rig2.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a).status == "waiting_for_person", "no cooldown after a lock")
        // A request that was waiting when the screen locked, the Mac slept or ShellBot closed: nobody answered. It does not read
        // as the person's no (12/24 on the real machine: "The person said no", and nobody had pressed anything).
        // The person's stop is a no, by voice too (which starts no cooldown), and says that they stopped it.
        for (reason, byPerson, want) in [("screen_locked", false, "expired"), ("sleep", false, "expired"), ("shellbot_gone", false, "expired"),
                                         ("terminated", false, "expired"), ("stop_key", true, "denied"), ("banner_stop", true, "denied"),
                                         ("grant_stop", true, "denied"), ("voice_stop", false, "denied")] {
            let rig3 = Rig()
            let asked = rig3.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
            guard let id = asked.result?["approval_id"] as? String else { throw TestFailure(message: "no request: \(asked.status)") }
            rig3.broker.endAll(reason: reason, personDenied: byPerson)
            let w = rig3.broker.handle(line: req("wait", ["approval_id": id]), caller: a)
            try expect(!w.ok && w.status == want && rig3.services.dismissed.contains(id), "waiting at \(reason): \(want), its panel closed: \(w.status)")
            try expect((w.result?["stopped"] as? Bool == true) == (want == "denied") && (w.error?.contains("The person stopped it") == true) == (want == "denied"),
                       "\(reason): says the person stopped it only when they did: \(w.error ?? "")")
            // a late Allow on the closed panel allows nothing
            rig3.services.results[id]?(.allow(foreground: true))
            try expect(rig3.policy.session(for: paneA) == nil && !rig3.policy.hasAnyPending, "\(reason): nothing left waiting, no session")
            let next = rig3.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a).status
            try expect(next == (byPerson ? "cooldown" : "waiting_for_person"), "\(reason): a cooldown only where there was one: \(next)")
        }
    }

    static func testVoiceTool() throws {
        let dir = testDir("voice")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let shellbot = callerIn(nil)               // ShellBot itself: not in a tab
        let a = callerIn(paneA)
        func state() -> [String: Any] { rig.broker.handle(line: req("voice", ["action": "state"]), caller: shellbot).result ?? [:] }
        let s0 = state()
        try expect(s0["sessions"] as? Int == 0 && s0["end_seq"] as? Int == 0 && s0["end_reason"] as? String == "", "empty state: \(s0)")
        try expect(Set(s0.keys) == ["action", "sessions", "end_reason", "end_seq"], "state holds counts and the reason only: \(s0.keys)")
        guard rig.grant(a, apps: ["com.apple.Notes"]) != nil else { throw TestFailure(message: "no session") }
        let s1 = state()
        try expect(s1["sessions"] as? Int == 1 && s1["apps"] == nil, "one session, no app names: \(s1)")
        // an AI in a tab cannot use it, neither to stop nor to read
        for action in ["stop", "state"] {
            let r = rig.broker.handle(line: req("voice", ["action": action]), caller: a)
            try expect(!r.ok && r.status == "not_from_a_tab", "a tab is refused (\(action)): \(r.status)")
        }
        try expect(rig.policy.session(for: paneA) != nil, "the refused stop ended nothing")
        let bad = rig.broker.handle(line: req("voice", ["action": "start"]), caller: shellbot)
        try expect(!bad.ok && bad.status == "bad_args", "no other action (no start, no extend): \(bad.status)")
        let expires = rig.policy.session(for: paneA)?.expiresAt
        _ = state()
        try expect(rig.policy.session(for: paneA)?.expiresAt == expires, "reading the state does not lengthen the session")
        let stop = rig.broker.handle(line: req("voice", ["action": "stop"]), caller: shellbot)
        try expect(stop.ok && stop.result?["ended"] as? Int == 1, "stop: \(stop.status) \(String(describing: stop.result))")
        try expect(rig.policy.session(for: paneA) == nil, "the session is over")
        let s2 = state()
        try expect(s2["sessions"] as? Int == 0 && s2["end_reason"] as? String == "voice_stop" && s2["end_seq"] as? Int == 1, "after: \(s2)")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        try expect(again.status == "waiting_for_person", "no cooldown after a voice stop, and a new session still needs the person: \(again.status)")
        // the other ends move the counter too: the stop key, a lock, the AI's own mac_stop, the time running out
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(state()["end_reason"] as? String == "stop_key" && state()["end_seq"] as? Int == 2, "stop key")
        let rig2 = Rig()
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 2") }
        _ = rig2.broker.handle(line: req("stop"), caller: a)
        let st2 = rig2.broker.handle(line: req("voice", ["action": "state"]), caller: shellbot).result ?? [:]
        try expect(st2["end_reason"] as? String == "stopped", "the AI's mac_stop: \(st2)")
        guard rig2.grant(a) != nil else { throw TestFailure(message: "no session 3") }
        rig2.clock.t += 24 * 3600
        rig2.broker.tick()
        let st3 = rig2.broker.handle(line: req("voice", ["action": "state"]), caller: shellbot).result ?? [:]
        try expect(st3["end_reason"] as? String == "expired" && st3["sessions"] as? Int == 0, "time ran out: \(st3)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.isEmpty ? "" : ((try? String(contentsOfFile: dir + "/" + files[0], encoding: .utf8)) ?? "")
        try expect(text.contains("\"voice:stop\"") && text.contains("voice_stop:sessions=1"), "the audit log has voice:stop")
        try expect(text.contains("refused:not_from_a_tab"), "the refused tab calls are logged")
        try expect(!text.contains("\"voice:state\""), "the once-a-second state reads are not audit lines")
    }

    // MARK: the helper ends with ShellBot

    static let launcherPath = "/Applications/ShellBot.app/Contents/MacOS/shellframe"

    static func addLauncher(_ t: FakeTable, _ pid: Int32) {
        t.add(pid, ppid: 1, path: launcherPath)
        t.idents[pid] = quotedValue(Paths.shellbotRequirement)
    }

    static func testHelperExitsWhenShellBotExits() throws {
        let t = tabWorld()                       // launcher 77
        addLauncher(t, 88)                       // a second ShellBot (two windows of the app, or a restart in flight)
        t.add(89, ppid: 1, path: launcherPath)   // same path, another identity: not ShellBot
        t.idents[89] = "someone.else"
        t.add(90, ppid: 78, path: launcherPath)  // ShellBot's identifier, but not started by launchd
        t.idents[90] = quotedValue(Paths.shellbotRequirement)
        t.add(91, ppid: 1, path: "/tmp/x/shellframe")   // same identifier, not inside an app bundle
        t.idents[91] = quotedValue(Paths.shellbotRequirement)
        let watcher = FakeWatcher()
        var ended: [String] = []
        let life = ShellBotLifetime(table: t, watcher: watcher) { ended.append($0) }
        try expect(life.start() == .watching([77, 88]), "watches the two real launchers, not the look-alikes: \(life.launchers())")
        try expect(Set(watcher.handlers.keys) == [77, 88], "one exit watch per launcher")
        try expect(ended.isEmpty, "still running")
        watcher.fire(77)
        try expect(ended.isEmpty, "one launcher left: the helper stays")
        watcher.fire(88)
        try expect(ended == ["helper_exit:shellbot_gone"], "the last one went: \(ended)")
        watcher.fire(88)
        watcher.fire(77)
        try expect(ended.count == 1, "it ends once")
        // A launcher that is already gone when the watch is registered counts as gone.
        let t2 = tabWorld()
        let w2 = FakeWatcher()
        w2.gone = [77]
        var ended2: [String] = []
        _ = ShellBotLifetime(table: t2, watcher: w2) { ended2.append($0) }.start()
        try expect(ended2 == ["helper_exit:shellbot_gone"], "a launcher that went before the watch: \(ended2)")
        // A launcher that appears later changes nothing: the helper only knows the ones from start-up.
        let t3 = tabWorld()
        let w3 = FakeWatcher()
        var ended3: [String] = []
        let life3 = ShellBotLifetime(table: t3, watcher: w3) { ended3.append($0) }
        _ = life3.start()
        addLauncher(t3, 120)
        w3.fire(77)
        try expect(ended3 == ["helper_exit:shellbot_gone"], "a new launcher later does not keep it alive: \(ended3)")
    }

    static func testHelperExitsWithoutShellBot() throws {
        let t = tabWorld()
        t.procs.removeValue(forKey: 77)
        let watcher = FakeWatcher()
        var ended: [String] = []
        let life = ShellBotLifetime(table: t, watcher: watcher) { ended.append($0) }
        try expect(life.start() == .noShellBot, "no launcher")
        try expect(ended == ["helper_exit:no_shellbot"], "ends at once: \(ended)")
        try expect(watcher.handlers.isEmpty, "nothing to watch")
        // A launcher whose running image fails the strict check is not one.
        let t2 = tabWorld()
        t2.dynamicFails = [77]
        var ended2: [String] = []
        try expect(ShellBotLifetime(table: t2, watcher: FakeWatcher()) { ended2.append($0) }.start() == .noShellBot,
                   "a launcher that fails the strict check does not count")
        try expect(ended2 == ["helper_exit:no_shellbot"], "…so it ends: \(ended2)")
    }

    static func testShellBotExitCancelsWithoutCooldown() throws {
        let dir = testDir("lifetime")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let a = callerIn(paneA), b = callerIn(paneB)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let h = rig.broker.handle(line: req("ask_human", ["reason": "log in"]), caller: a)
        let handoffId = h.result?["handoff_id"] as? String ?? ""
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: b)
        let approvalId = r.result?["approval_id"] as? String ?? ""
        try expect(!handoffId.isEmpty && !approvalId.isEmpty && rig.policy.hasAnyPending, "a session, a hand-over and a pending approval")
        let watcher = FakeWatcher()
        var exits = 0
        let life = ShellBotLifetime(table: rig.table, watcher: watcher) { note in
            if note == ShellBotLifetime.goneNote { rig.broker.shellBotGone() }
            exits += 1
        }
        _ = life.start()
        watcher.fire(77)
        try expect(exits == 1, "one exit")
        try expect(rig.policy.session(for: paneA) == nil, "the session ended")
        try expect(!rig.policy.hasAnyPending, "the approval is cancelled")
        try expect(rig.services.dismissed.contains(approvalId) && rig.services.dismissed.contains(handoffId), "both panels closed")
        let w = rig.broker.handle(line: req("wait", ["approval_id": approvalId]), caller: b)
        try expect(w.status == "expired", "the cancelled approval reads as not answered, not as a no: \(w.status)")
        let hw = rig.broker.handle(line: req("wait", ["handoff_id": handoffId]), caller: a)
        try expect(!hw.ok && hw.status == "expired" && hw.result?["handoff_over"] as? Bool == true, "the hand-over is over, and nobody handed it back: \(hw.status)")
        try expect(rig.policy.activeLimit(for: paneA) == nil && rig.policy.activeLimit(for: paneB) == nil, "no cooldown, no lock-out")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: b)
        try expect(again.status == "waiting_for_person", "the next request is not refused: \(again.status)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8)
        try expect(text.contains("helper_exit:shellbot_gone"), "the log line is written")
        try expect(text.contains("shellbot_gone:sessions=1,approvals=1"), "and what ended with it")
    }

    static func testLauncherRuleIsShared() throws {
        // The tab check and the lifetime ask TrustedClients.isLauncher, so they cannot drift apart.
        let t = tabWorld()
        let l = t.info(77)!
        try expect(TrustedClients.isLauncher(l, table: t, requirement: Paths.shellbotRequirement), "the launcher passes")
        t.dynamicFails = [77]
        try expect(!TrustedClients.isLauncher(l, table: t, requirement: Paths.shellbotRequirement), "a failed strict check does not")
        t.dynamicFails = []
        t.add(95, ppid: 78, path: launcherPath)
        t.idents[95] = quotedValue(Paths.shellbotRequirement)
        try expect(!TrustedClients.isLauncher(t.info(95)!, table: t, requirement: Paths.shellbotRequirement), "a child of the app does not")
        // And the tab check still finds its clients through the same rule.
        try expect(Self.scan(tabWorld()) != .none, "the client scan still works")
    }

    // MARK: ask_human

    static func handoff(_ rig: Rig, _ caller: CallerInfo, _ reason: String = "Please log in") -> Reply {
        rig.broker.handle(line: req("ask_human", ["reason": reason]), caller: caller)
    }

    static func testAskHumanFreezes() throws {
        for foreground in [false, true] {
            let rig = Rig()
            let a = callerIn(paneA), b = callerIn(paneB)
            guard let sa = rig.grant(a, foreground: foreground), let sb = rig.grant(b, foreground: foreground) else {
                throw TestFailure(message: "no sessions")
            }
            let h = handoff(rig, a)
            let id = h.result?["handoff_id"] as? String ?? ""
            try expect(h.ok && h.status == "waiting_for_person" && id.hasPrefix("h-"), "waiting_for_person with a handoff_id: \(h.status)")
            // The panel is the approval panel's: same facts, the AI's words in the "AI says" box, one button.
            guard let shown = rig.services.presented.last, shown.id == id else { throw TestFailure(message: "no panel") }
            try expect(shown.model.kind == .handoff && shown.model.aiSays == "Please log in" && shown.model.sessionName == "sf_s1", "panel model")
            try expect(shown.model.apps.map { $0.bundleID } == ["com.apple.Notes"], "the apps are the session's, found by the helper")
            // Every action of that session is frozen, in both modes, reads included.
            for mode in [Mode.background, .foreground] {
                for tier in [Tier.L1, .L2, .L2F, .L3] {
                    let d = rig.policy.allowed(tier: tier, session: sa, mode: mode)
                    try expect(d == .frozen, "foregroundAllowed=\(foreground) \(tier) \(mode): \(d)")
                }
                try expect(rig.policy.allowed(tier: .L0, session: sa, mode: mode) == .allow, "L0 stays")
            }
            let apps = rig.broker.handle(line: req("apps"), caller: a)
            try expect(!apps.ok && apps.status == "frozen", "apps: \(apps.status)")
            // Another pane's session is not touched.
            try expect(rig.policy.allowed(tier: .L2, session: sb, mode: .background) == .allow, "the other pane is not frozen")
            try expect(rig.broker.handle(line: req("apps"), caller: b).ok, "and still reads")
            // One at a time per pane, and no new session request while the person has the tab.
            let second = handoff(rig, a)
            try expect(!second.ok && second.status == "handoff_open", "a second hand-over: \(second.status)")
            let sr = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
            try expect(!sr.ok && sr.status == "handoff_open", "a session request meanwhile: \(sr.status)")
            // It counts toward nothing.
            try expect(rig.policy.activeLimit(for: paneA) == nil, "no limit started")
            // wait
            let w = rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a)
            try expect(w.ok && w.status == "still_waiting" && (w.result?["handoff_id"] as? String) == id, "still_waiting: \(w.status)")
            let other = rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: b)
            try expect(!other.ok && other.status == "not_your_handoff", "another pane cannot wait on it: \(other.status)")
            try expect(rig.broker.handle(line: req("wait", ["handoff_id": "h-nope"]), caller: a).status == "unknown_handoff", "unknown id")
            try expect(rig.broker.handle(line: req("wait", ["handoff_id": id, "approval_id": "a-1"]), caller: a).status == "bad_args", "exactly one id")
            // Nothing the caller can send hands it back; only the panel does.
            for tool in ["hand_back", "handed_back", "resolve", "stop_handoff"] {
                _ = rig.broker.handle(line: req(tool, ["handoff_id": id]), caller: a)
            }
            try expect(rig.policy.allowed(tier: .L2, session: sa, mode: .background) == .frozen, "still frozen after guesses")
            // The person clicks.
            rig.services.results[id]?(.handBack)
            let done = rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a)
            try expect(done.ok && done.status == "handed_back", "handed_back: \(done.status)")
            for tier in [Tier.L1, .L2, .L3] {
                let d = rig.policy.allowed(tier: tier, session: sa, mode: .background)
                try expect(d != .frozen, "\(tier) runs again: \(d)")
            }
            try expect(rig.broker.handle(line: req("apps"), caller: a).ok, "apps again")
            try expect(rig.policy.activeLimit(for: paneA) == nil, "a hand-back starts no cooldown")
            try expect(handoff(rig, a).status == "waiting_for_person", "a new hand-over can be opened")
        }
    }

    static func testAskHumanNeedsHardwareClick() throws {
        // The hand-back button is gated like Allow, by the same pure functions.
        let control = CGRect(x: 100, y: 20, width: 200, height: 30)
        let inside = CGPoint(x: 150, y: 35)
        func genuine(up: Bool = true, panel: Bool = true, age: TimeInterval = 0.1, at: CGPoint = inside, pid: Int64 = 0) -> Bool {
            HardwareClick.isGenuine(isLeftMouseUp: up, inThisPanel: panel, age: age, locationInWindow: at,
                                    controlFrameInWindow: control, sourcePid: pid)
        }
        try expect(genuine(), "a fresh left mouse-up inside the control, source pid 0: a real click")
        try expect(!genuine(pid: 4242), "an event an app posted (CGEventPost, accessibility) carries its pid")
        try expect(!genuine(pid: 1), "any non-zero source is refused")
        try expect(!genuine(up: false), "not a mouse-up")
        try expect(!genuine(panel: false), "an event of another window")
        try expect(!genuine(age: 2.5), "a stale event")
        try expect(!genuine(at: CGPoint(x: 50, y: 35)), "a real click elsewhere in the panel cannot vouch for this button")
        try expect(!genuine(at: CGPoint(x: 150, y: 5)), "just outside the control")
        // CoverGate: no press without a mouse-down, none while covered, none in the first second.
        var g = CoverGate(shownAt: 0)
        feed(&g, from: 0, to: 3, covered: false)
        try expect(g.mouseUp(at: 3, covered: false) == .reject(reason: "no_mouse_down"), "an accessibility press has no mouse-down")
        g.mouseDown(at: 3.1, covered: false)
        try expect(g.mouseUp(at: 3.2, covered: false) == .accept, "a clean press counts")
        var young = CoverGate(shownAt: 10)
        feed(&young, from: 10, to: 10.5, covered: false)
        young.mouseDown(at: 10.5, covered: false)
        try expect(young.mouseUp(at: 10.6, covered: false) == .reject(reason: "covered_before_down"), "not in the first second")
        var cov = CoverGate(shownAt: 0)
        feed(&cov, from: 0, to: 3, covered: false)
        feed(&cov, from: 3, to: 3.2, covered: true)
        cov.mouseDown(at: 3.2, covered: true)
        try expect(cov.mouseUp(at: 3.3, covered: false) == .reject(reason: "covered_before_down"), "not while covered")
        // The hand-over panel's model: the helper's facts, then the AI's words in one plain box, the button text.
        let rig = Rig()
        let a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        _ = handoff(rig, a, "Do this:\u{07}\nlog in " + String(repeating: "x", count: 400))
        guard let model = rig.services.presented.last?.model else { throw TestFailure(message: "no panel") }
        try expect(model.kind == .handoff && model.aiSays.count == 300 && !model.aiSays.contains("\u{07}") && !model.aiSays.contains("\n"),
                   "the AI's words are plain text, at most 300 characters")
        try expect(model.factLines.contains { $0.contains("sf_s1") } && model.factLines.contains { $0.contains("com.apple.Notes") },
                   "the facts are the helper's: \(model.factLines)")
        try expect(model.strings.handBack == "Done, hand it back to the AI" && PanelStrings.zhHant.handBack == "我做完了，交還給 AI", "button words")
    }

    static func testAskHumanEndsWithoutCooldown() throws {
        // Only the person's own click (or closing the window) is "handed back"; whatever else ends it says so, by status and by mark.
        for (label, want, stopped, end) in [
            ("the button", "handed_back", false, { (r: Rig, h: String) in r.services.results[h]?(.handBack) }),
            ("the stop key", "denied", true, { r, _ in r.broker.endAll(reason: "stop_key", personDenied: true) }),
            ("the banner's Stop", "denied", true, { r, _ in r.broker.stopFromBanner() }),
            ("a stop by voice", "denied", true, { r, _ in r.broker.endAll(reason: "voice_stop", personDenied: false) }),
            ("the screen lock", "expired", false, { r, _ in r.broker.endAll(reason: "screen_locked", personDenied: false) }),
            ("sleep", "expired", false, { r, _ in r.broker.endAll(reason: "sleep", personDenied: false) }),
            ("ShellBot closing", "expired", false, { r, _ in r.broker.shellBotGone() }),
            ("the tab gone", "expired", false, { r, _ in _ = r.broker.endPane(paneA) }),
        ] as [(String, String, Bool, (Rig, String) -> Void)] {
            let r = Rig(), c = callerIn(paneA)
            guard r.grant(c) != nil, let h = handoff(r, c).result?["handoff_id"] as? String else { throw TestFailure(message: "\(label): no hand-over") }
            end(r, h)
            let w = r.broker.handle(line: req("wait", ["handoff_id": h]), caller: c)
            try expect(w.status == want && (w.result?["stopped"] as? Bool == true) == stopped && (w.result?["handoff_over"] as? Bool == true) == (want != "handed_back"),
                       "a hand-over ended by \(label): \(w.status) \(String(describing: w.result))")
            r.services.results[h]?(.handBack)
            try expect(r.broker.handle(line: req("wait", ["handoff_id": h]), caller: c).status == want, "\(label): a late click changes nothing")
            try expect(r.policy.activeLimit(for: paneA) == nil, "\(label): no cooldown")
        }
        // closing the panel
        var rig = Rig()
        var a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        var id = handoff(rig, a).result?["handoff_id"] as? String ?? ""
        rig.services.results[id]?(.handBack)
        try expect(rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a).status == "handed_back", "a closed panel is handed back")
        try expect(rig.policy.activeLimit(for: paneA) == nil, "no cooldown after a close")
        // the session running out
        rig = Rig(); a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        id = handoff(rig, a).result?["handoff_id"] as? String ?? ""
        rig.clock.t += 901
        rig.broker.tick()
        try expect(rig.services.dismissed.contains(id), "the panel is closed when the session runs out")
        let out = rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a)
        try expect(out.status == "expired" && out.result?["handoff_over"] as? Bool == true, "the session ran out: not handed back: \(out.status)")
        try expect(rig.policy.activeLimit(for: paneA) == nil, "no cooldown after an expiry")
        // the stop tool
        rig = Rig(); a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        id = handoff(rig, a).result?["handoff_id"] as? String ?? ""
        _ = rig.broker.handle(line: req("stop"), caller: a)
        try expect(rig.services.dismissed.contains(id) && rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a).status == "expired",
                   "the AI's own stop voids it (nobody handed it back) and closes the panel")
        try expect(rig.policy.activeLimit(for: paneA) == nil, "no cooldown after the AI's own stop")
        // the stop key (it counts as a deny for approvals, never for a hand-over)
        rig = Rig(); a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        id = handoff(rig, a).result?["handoff_id"] as? String ?? ""
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(rig.services.dismissed.contains(id), "the stop key closes the panel")
        let key = rig.broker.handle(line: req("wait", ["handoff_id": id]), caller: a)
        try expect(key.status == "denied" && key.result?["stopped"] as? Bool == true && key.result?["handoff_over"] as? Bool == true, "the stop key: stopped, not handed back: \(key.status)")
        try expect(rig.policy.activeLimit(for: paneA) == nil, "and starts no cooldown")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: a)
        try expect(again.status == "waiting_for_person", "the next session request is allowed: \(again.status)")
        // the tab is no longer a ShellBot tab: the session ends and the panel goes
        rig = Rig(); a = callerIn(paneA)
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        id = handoff(rig, a).result?["handoff_id"] as? String ?? ""
        rig.table.procs.removeValue(forKey: 5000)          // the tab's ShellBot client is gone
        rig.clock.t += 6
        let r = rig.broker.handle(line: req("apps"), caller: a)
        try expect(!r.ok, "the tab check fails: \(r.status)")
        try expect(rig.services.dismissed.contains(id) && rig.policy.openHandoffs().isEmpty, "the hand-over ends with the session")
    }

    static func testAskHumanNeedsSession() throws {
        let rig = Rig()
        let a = callerIn(paneA)
        let none = handoff(rig, a)
        try expect(!none.ok && none.status == "no_session", "no session, no hand-over: \(none.status)")
        let outside = rig.broker.handle(line: req("ask_human", ["reason": "x"]), caller: .notInTab(peerPid: 999))
        try expect(!outside.ok && outside.status == "not_in_tab", "outside a tab: \(outside.status)")
        guard rig.grant(a) != nil else { throw TestFailure(message: "no session") }
        let noReason = rig.broker.handle(line: req("ask_human"), caller: a)
        try expect(!noReason.ok && noReason.status == "bad_args", "a reason is required: \(noReason.status)")
        let blank = rig.broker.handle(line: req("ask_human", ["reason": "   "]), caller: a)
        try expect(!blank.ok && blank.status == "bad_args", "a blank reason: \(blank.status)")
        let num = rig.broker.handle(line: req("ask_human", ["reason": 5]), caller: a)
        try expect(!num.ok && num.status == "bad_args", "a reason that is not text: \(num.status)")
        try expect(rig.policy.openHandoffs().isEmpty && rig.services.presented.count == 1, "none of those opened a panel (the one is the session's)")
        // Another AI program in the same tab is not the one the session was given to.
        let other = rig.broker.handle(line: req("ask_human", ["reason": "x"]), caller: callerIn(paneA, ai: .codex))
        try expect(!other.ok && other.status == "ai_mismatch", "ai_mismatch: \(other.status)")
        // status shows it, and it still answers while the session is frozen
        let ok = handoff(rig, a)
        let st = rig.broker.handle(line: req("status"), caller: a)
        try expect(st.ok && (st.result?["pending_handoff"] as? String) == (ok.result?["handoff_id"] as? String), "status names the open hand-over")
    }
}
#endif
