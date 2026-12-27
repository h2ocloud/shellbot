import Carbon.HIToolbox
import CoreGraphics
import Foundation

// Unit tests of live mode (experimental). Built only into the SELFTEST helper, with SelfTest.swift.

final class FakeLive: LiveBackend {
    var accessibility = true
    var screenRecording = true
    var streaming = false
    var started = 0
    var stopped = 0
    var frame: LiveFrame?
    private let lock = NSLock()
    private var _performed: [String] = []
    var performed: [String] { lock.lock(); defer { lock.unlock() }; return _performed }
    var hit: HitInfo? = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
    var panels: [CGRect] = []
    var input: TimeInterval = 100
    var ownPost: TimeInterval = 1e9
    var front: RunningApp? = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
    var elems: [LiveElement] = []
    var banner = false
    var fx: [String] = []
    var requested = 0
    /// What the screen-after wait gets: `afterFrame` when set (nil: no picture could be had), else the current frame.
    var settleCalls = 0
    var afterUnavailable = false
    var afterFrame: LiveFrame?
    var waitingTexts: [String?] = []

    init() { frame = FakeLive.makeFrame(seq: 1, shade: 10) }

    static func makeFrame(seq: Int, shade: UInt8) -> LiveFrame {
        let ctx = CGContext(data: nil, width: 8, height: 5, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        return LiveFrame(seq: seq, at: 0, image: ctx.makeImage()!, display: CGRect(x: 0, y: 0, width: 1600, height: 1000),
                         thumb: [UInt8](repeating: shade, count: 576))
    }

    func startStream() { streaming = true; started += 1 }
    func stopStream() { streaming = false; stopped += 1 }
    func latest() -> LiveFrame? { frame }
    func waitForChange(than: [UInt8]?, timeout: TimeInterval) -> LiveFrame? {
        if let f = frame, LiveRules.changed(than, f.thumb) { return f }
        return nil
    }
    func settledFrame(after actionAt: TimeInterval, before: [UInt8]?) -> LiveFrame? {
        settleCalls += 1
        return afterUnavailable ? nil : (afterFrame ?? frame)
    }
    func setWaiting(_ text: String?) { waitingTexts.append(text) }
    func jpeg(_ frame: LiveFrame, maxEdge: Int) -> (data: Data, width: Int, height: Int)? { (Data([1, 2, 3]), 1280, 800) }
    func frontApp() -> RunningApp? { front }
    var frontWindow: FrontWindow = .on(CGRect(x: 100, y: 100, width: 600, height: 400))
    func frontWindowState() -> FrontWindow { frontWindow }
    let hands = FakeHands()
    var keysOK: Bool { get { hands.plainLayout } set { hands.plainLayout = newValue } }
    func displays() -> [CGRect] { [CGRect(x: 0, y: 0, width: 1600, height: 1000), CGRect(x: 1600, y: 0, width: 1080, height: 1920)] }
    func elements(within display: CGRect, limit: Int) -> (title: String, items: [LiveElement]) { ("Untitled", elems) }
    func ocr(_ frame: LiveFrame) -> [(text: String, rect: CGRect)] { [("hello", CGRect(x: 160, y: 100, width: 160, height: 20))] }
    func hitTest(_ p: CGPoint) -> HitInfo? {
        lookups += 1
        // our own window still lies over the point: it has nothing to say about it any more, and no other app is asked (hitOnce)
        if windowOver { return HitInfo(role: "", title: "", pid: 321, bundleID: hit?.bundleID) }
        return hits[Int(p.x)] ?? hit
    }
    var lookups = 0
    /// The approval window fades out after the answer: it is over the target until someone waits for it (`never`: it does not go).
    var windowOver = false, windowNeverGoes = false
    var waitedForWindow = 0
    func approvalWindowGone() -> Bool {
        waitedForWindow += 1
        if !windowNeverGoes { windowOver = false }
        return !windowOver
    }
    /// What is at a point with this x, when it is not `hit` (a drag's end).
    var hits: [Int: HitInfo] = [:]
    var opened: [Bool] = []
    func openPageNames(wait: Bool) { opened.append(wait) }
    var webAppIDs: Set<String> = []
    func isWebApp(_ bundleID: String?) -> Bool { webAppIDs.contains(bundleID ?? "") }
    /// What a listed element says now, when it changed since; `gone`: nothing any more.
    var changedTo: LiveElement?
    var gone = false
    func reread(_ e: LiveElement) -> LiveElement? { gone ? nil : (changedTo ?? e) }
    var windowTitleText: String?
    func windowTitle(_ ref: AnyObject?) -> String? { windowTitleText }
    var focusedHit: HitInfo? = nil
    func focused() -> HitInfo? { focusedHit }
    var consentPage = false
    func consents(_ ref: AnyObject?) -> Bool { consentPage }
    /// The page addresses around a target; `pagesNext`, when set, is what every later read gives (a page that changed).
    var appElems: [Int32: [LiveElement]] = [:]
    var pids: [String: Int32] = [:]
    func pid(bundleID: String) -> Int32? { pids[bundleID] }
    var openedPids: [Int32] = []
    var appReads = 0
    func appElements(pid: Int32, limit: Int) -> (title: String, items: [LiveElement]) { appReads += 1; return ("Inbox", appElems[pid] ?? []) }
    var appFocuses: [Int32: (role: String, editable: Bool)] = [:]
    func appFocus(pid: Int32) -> (role: String, editable: Bool)? { appFocuses[pid] }
    func openPageNames(pid: Int32, wait: Bool) { openedPids.append(pid) }
    var pages: [String]? = nil
    var pagesNext: [String]?? = nil
    var pageReads: [PageTarget] = []
    func pageAddresses(_ target: PageTarget) -> [String]? {
        pageReads.append(target)
        if pageReads.count > 1, let next = pagesNext { return next }
        return pages
    }
    /// Pids the test names (an element of the front app); any other pid is TextEdit.
    var bundles: [Int32: String] = [:]
    func bundleID(pid: Int32) -> String? { bundles[pid] ?? ("com.apple.TextEdit") }
    /// What the real backend finds at the target once the pointer has arrived (nil: the same as `hit`), and whether the person's
    /// mouse moved during the glide. Both go through the same `LiveRules` the real backend uses.
    var hitOnArrival: HitInfo?
    var personMovesInGlide = false
    private var _contexts: [StepContext] = []
    var contexts: [StepContext] { lock.lock(); defer { lock.unlock() }; return _contexts }
    func perform(_ op: LiveOp, context: StepContext) -> String? {
        lock.lock(); defer { lock.unlock() }
        _contexts.append(context)
        if RealLiveBackend.glideTarget(op, context) != nil {
            if personMovesInGlide, LiveRules.personMovedDuringGlide(secondsSinceInput: 0.05, glideElapsed: 0.2) { return "person_active" }
            if let problem = LiveRules.arrivalProblem(expected: context.expected, now: hitOnArrival ?? hit) { return problem }
        }
        _performed.append(op.kindName)
        if case .type(let text) = op {
            hands.sinceAnswer = context.answeredAt.map { ProcessInfo.processInfo.systemUptime - $0 }
            hands.sinceOwnPost = ownPost
            let r = Typing.run(text, web: LiveRules.category(bundleID: front?.bundleID) == .browser || isWebApp(front?.bundleID), hands: hands)
            context.typing.result = r
            return r.error
        }
        return nil
    }
    func secondsSinceInput() -> TimeInterval { input }
    func secondsSinceOwnPost() -> TimeInterval { ownPost }
    func ownPanelFrames() -> [CGRect] { panels }
    func crop(_ frame: LiveFrame, around: CGRect?) -> Data? { Data([9]) }
    func setBanner(_ on: Bool) { banner = on }
    func setFx(cursor: Bool, screen: Bool) { fx.append("\(cursor),\(screen)") }
    func requestPermissions() { requested += 1 }
}

extension Rig {
    /// A live session for `caller`: asked with live: true, the person ticks the live box.
    @discardableResult
    func grantLive(_ caller: CallerInfo, live fake: FakeLive) -> Session? {
        broker.live = fake
        let r = broker.handle(line: req("session_request", ["apps": ["com.apple.TextEdit"], "reason": "test", "live": true]),
                              caller: caller)
        guard r.status == "waiting_for_person", let id = (r.result?["approval_id"]) as? String else { return nil }
        services.results[id]?(.allow(foreground: false, live: true))
        return policy.session(for: caller.pane)
    }

    /// A live session with "don't ask each step" for `minutes`, as the panel would give it.
    @discardableResult
    func grantFree(_ caller: CallerInfo, live fake: FakeLive, minutes: Int = 30, liveTicked: Bool = true, apps: [String] = [],
                   full: Bool = false) -> Session? {
        broker.live = fake
        let r = broker.handle(line: req("session_request", ["apps": apps, "reason": "test", "live": true]),
                              caller: caller)
        guard r.status == "waiting_for_person", let id = (r.result?["approval_id"]) as? String else { return nil }
        services.results[id]?(.allow(foreground: false, live: liveTicked, freeMinutes: minutes, fullTrust: full))
        return policy.session(for: caller.pane)
    }

    func lookSeq(_ caller: CallerInfo) -> Int? {
        let r = broker.handle(line: req("look"), caller: caller)
        return (r.result?["frame"] as? [String: Any])?["seq"] as? Int
    }

    /// Polls `wait` until the step is settled (the step runs on a background queue).
    func settle(_ caller: CallerInfo, _ stepId: String) -> Reply {
        var r = broker.handle(line: req("wait", ["approval_id": stepId]), caller: caller)
        var n = 0
        while r.status == "still_waiting" && n < 100 {
            usleep(20_000)
            r = broker.handle(line: req("wait", ["approval_id": stepId]), caller: caller)
            n += 1
        }
        return r
    }
}

extension SelfTest {
    static let liveTests: [(String, () throws -> Void)] = [
        ("test_live_needs_the_ask_and_the_persons_tick", testLiveNeedsAskAndTick),
        ("test_live_panel_shows_live_box_only_when_asked", testLiveBoxOnlyWhenAsked),
        ("test_live_window_starts_ticked_for_a_verified_ai_only", testLiveWindowStartsTicked),
        ("test_one_allow_is_enough_for_a_browser_task", testOneAllowForABrowserTask),
        ("test_free_run_enter_in_a_web_message_box_asks", testFreeRunEnterInWebPage),
        ("test_free_run_making_a_key_asks", testFreeRunMakingAKey),
        ("test_free_run_covers_only_the_listed_apps", testFreeRunScope),
        ("test_free_run_consent_sharing_and_system_questions_ask", testFreeRunConsentAndSharing),
        ("test_free_run_password_script_address_and_developer_tools_ask", testFreeRunInputs),
        ("test_type_refuses_control_and_function_key_characters", testTypeRefusesKeyCharacters),
        ("test_typing_or_putting_in_a_key_asks_anywhere", testSecretsAsk),
        ("test_continue_on_a_sign_in_page_asks", testConsentPage),
        ("test_allow_says_what_it_gives", testAllowTitle),
        ("test_a_click_on_a_buttons_text_reads_the_button", testPressedElement),
        ("test_the_log_names_app_and_control_never_the_typed_text", testAuditTarget),
        ("test_a_five_field_form_needs_two_windows", testFiveFieldForm),
        ("test_live_tools_refused_without_a_live_session", testLiveRefusedWithoutLive),
        ("test_live_look_returns_frame_elements_and_ocr", testLiveLook),
        ("test_live_step_needs_a_fresh_look", testLiveStaleSeq),
        ("test_live_plain_click_runs", testLivePlainClick),
        ("test_live_unverified_ai_asks_for_every_step", testLiveUnverifiedAsks),
        ("test_live_steps_frozen_while_a_step_or_approval_waits", testLiveFrozen),
        ("test_live_steps_frozen_while_any_tab_hands_over", testLiveFrozenByHandoff),
        ("test_live_click_on_a_helper_panel_is_refused", testLiveWouldHitPanel),
        ("test_live_blocked_apps_are_refused", testLiveBlocked),
        ("test_live_unknown_target_app_is_refused", testLiveUnknownApp),
        ("test_live_remote_desktop_and_vpn_are_refused", testLiveRemoteAndVPNBlocked),
        ("test_live_typing_into_terminal_and_power_tools_asks", testLivePowerToolsAsk),
        ("test_live_open_says_whether_the_app_came_forward", testLiveOpenFront),
        ("test_live_step_panel_warns_on_close_keys_and_app_change", testLiveStepWarnings),
        ("test_live_capture_follows_the_front_window", testLiveCaptureFollowsFrontWindow),
        ("test_live_keys_refused_when_the_front_window_is_not_in_the_frame", testLiveKeysNeedVisibleWindow),
        ("test_live_keys_refused_when_the_front_app_has_no_window", testLiveKeysRefusedWithNoWindow),
        ("test_live_type_says_how_the_text_went_in", testLiveTypeVia),
        ("test_live_menu_items_that_close_or_delete_ask_in_red", testLiveClosingMenuItemsAsk),
        ("test_live_send_button_asks", testLiveSendAsks),
        ("test_live_typing_a_line_break_in_chat_asks", testLiveTypingEnterInChatAsks),
        ("test_live_person_active_pauses_steps", testLivePersonActive),
        ("test_helper_own_synthetic_click_is_not_hardware", testOwnClickNotHardware),
        ("test_live_denied_step_never_runs", testLiveDeniedNeverRuns),
        ("test_live_stream_only_while_a_live_session_exists", testLiveStreamLifecycle),
        ("test_a_step_waiting_when_the_person_stops_is_denied_and_otherwise_not_answered", testStepWaitingWhenStopped),
        ("test_live_key_combos_parse", testLiveCombos),
        ("test_live_frame_to_screen_mapping", testLiveMapping),
        ("test_permissions_tool_rate_limit_and_relaunch", testPermissionsTool),
        ("test_free_run_needs_live_a_verified_ai_and_a_listed_length", testFreeRunGrant),
        ("test_free_run_steps_asked_only_for_the_app_kind_run", testFreeRunRuns),
        ("test_free_run_irreversible_steps_still_ask", testFreeRunStillAsks),
        ("test_free_run_delete_key_in_a_mail_or_chat_list_asks", testFreeRunDeleteKeyInList),
        ("test_delete_in_a_web_area_is_typing_only_when_it_can_be_edited_in_a_measured_app", testDeleteInEditableArea),
        ("test_free_run_goes_by_page_names_only_in_chrome_other_browsers_ask_every_step", testFreeRunOtherBrowsers),
        ("test_close_button_and_trash_drop_ask_in_every_mode", testCloseButtonAndTrashAsk),
        ("test_hit_under_the_frame_skips_macos_screen_layers_and_finds_the_app", testHitUnderFrameOwner),
        ("test_hit_under_the_frame_terminal_and_send_still_ask_unread_asks", testHitUnderFrameAsks),
        ("test_free_run_refuses_finance_apps", testFreeRunFinance),
        ("test_full_trust_needs_a_free_run_and_its_own_box", testFullTrustGrant),
        ("test_full_trust_sorts_every_reason", testFullTrustSorting),
        ("test_full_trust_runs_what_a_free_run_asked", testFullTrustRuns),
        ("test_full_trust_delete_goes_on_after_10_seconds_unless_denied", testFullTrustGoesOn),
        ("test_full_trust_payment_is_skipped_without_an_answer", testFullTrustMoney),
        ("test_full_trust_finance_apps_still_refused", testFullTrustFinance),
        ("test_full_trust_enter_in_a_payment_or_card_field_pays", testFullTrustPaymentFields),
        ("test_full_trust_going_on_by_itself_checks_the_front_app_and_the_person_again", testFullTrustGoesOnChecksAgain),
        ("test_free_run_is_logged_and_ends_with_lock_stop_or_time", testFreeRunLogAndEnd),
        ("test_real_backend_image_helpers_without_permissions", testRealImageHelpers),
        ("test_fx_flags_absent_or_odd_is_on_only_false_is_off", testFxFlags),
        ("test_fx_screen_frame_shows_only_for_a_live_session_with_its_switch_on", testFxScreenDecision),
        ("test_fx_cursor_glow_fades_1_5_seconds_after_the_last_action", testFxCursorFade),
        ("test_fx_reduce_motion_means_no_animation", testFxReduceMotion),
        ("test_fx_geometry_is_a_thin_ring_and_the_overlay_never_covers_the_tip", testFxGeometry),
        ("test_glide_duration_easing_steps_and_endpoints", testGlideMath),
        ("test_overlay_window_never_contains_the_arrow_tip", testOverlayFrame),
        ("test_field_outline_frame_comes_from_the_focused_fields_frame", testOutlineFrame),
        ("test_arrival_recheck_acts_on_the_same_hit_and_refuses_a_changed_one", testArrivalRecheck),
        ("test_an_approved_step_waits_for_its_own_window_to_be_gone", testApprovedWhileTheWindowFades),
        ("test_person_moving_during_the_glide_stops_the_step", testPersonMovesInGlide),
        ("test_banner_app_name_comes_from_the_steps_context", testBannerNameFromContext),
        ("test_fx_switches_reach_the_backend_and_change_nothing_else", testFxRequestFlags),
        ("test_step_banner_phrases_are_fixed_and_never_carry_the_ais_text", testStepNotePhrases),
        ("test_the_ais_words_reach_only_the_banner_and_the_banner_has_two_lines", testIntent),
        ("test_step_outline_lands_on_the_target_frame_only_when_it_is_on_a_display", testStepGlowCentre),
        ("test_free_run_hint_shows_from_the_third_panel_of_a_session", testFreeRunHint),
        ("test_banner_stop_ends_everything_like_the_stop_key_with_a_cooldown", testBannerStop),
        ("test_settle_decides_from_frame_times_the_screen_has_stopped_moving", testSettleVerdict),
        ("test_live_actions_carry_the_screen_after_them_and_it_becomes_the_look", testLiveActionsCarryScreen),
        ("test_live_approved_step_carries_the_screen_too", testLiveApprovedStepCarriesScreen),
        ("test_watch_baseline_is_the_end_of_the_last_action_when_newer_than_the_last_look", testWatchBaseline),
        ("test_sf_speech_bar_is_told_by_its_exact_path_never_a_look_alike", testSpeechBarPath),
        ("test_waiting_phrase_is_fixed_and_its_minutes_are_the_helpers_own", testWaitingPhrase),
        ("test_voice_waiting_shows_until_a_step_or_the_end_and_a_tab_cannot_ask", testVoiceWaiting),
        ("test_voice_switched_changes_only_the_words_of_a_shellbot_refusal_and_never_reaches_the_log", testVoiceSwitched),
    ]

    static func testLiveNeedsAskAndTick() throws {
        // Asked and ticked: live, and the pointer comes with it.
        let rig = Rig()
        let fake = FakeLive()
        guard let s = rig.grantLive(callerIn(paneA), live: fake) else { throw TestFailure(message: "no session") }
        try expect(s.live && s.foregroundAllowed, "asked + ticked → live with foreground")
        // Not asked, but a (forged) panel result says live: still not live.
        let rig2 = Rig()
        rig2.broker.live = fake
        let r = rig2.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no approval") }
        rig2.services.results[id]?(.allow(foreground: false, live: true))
        try expect(rig2.policy.session(for: paneA)?.live == false, "live without the ask stays off")
        // Asked, not ticked: not live.
        let rig3 = Rig()
        rig3.broker.live = fake
        let r3 = rig3.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "live": true]), caller: callerIn(paneA))
        guard let id3 = r3.result?["approval_id"] as? String else { throw TestFailure(message: "no approval 3") }
        rig3.services.results[id3]?(.allow(foreground: false))
        try expect(rig3.policy.session(for: paneA)?.live == false, "asked but not ticked stays off")
    }

    static func testLiveBoxOnlyWhenAsked() throws {
        let rig = Rig()
        _ = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "live": true]), caller: callerIn(paneA))
        try expect(rig.services.presented.last?.model.liveAsked == true, "live asked → box")
        let rig2 = Rig()
        _ = rig2.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"], "live": "yes"]), caller: callerIn(paneA))
        try expect(rig2.services.presented.last?.model.liveAsked == false, "only a JSON true asks")
    }

    /// The defaults of the window for a live request: one Allow lets a verified AI finish; nothing is ticked otherwise.
    static func testLiveWindowStartsTicked() throws {
        try expect(PanelDefaults.ticked(liveAsked: true, verified: true), "live asked by a verified AI: ticked")
        try expect(!PanelDefaults.ticked(liveAsked: true, verified: false), "an unverified AI: not ticked")
        try expect(!PanelDefaults.ticked(liveAsked: false, verified: true), "live not asked: not ticked")
        try expect(PanelDefaults.freeTicked(liveAsked: true, verified: true, namedApps: true), "apps named: \"don't ask\" is ticked too")
        try expect(!PanelDefaults.freeTicked(liveAsked: true, verified: true, namedApps: false), "no app named: it is not")
        try expect(!PanelDefaults.freeTicked(liveAsked: true, verified: false, namedApps: true)
                   && !PanelDefaults.freeTicked(liveAsked: false, verified: true, namedApps: true), "nor for an unverified AI, nor without live")
        try expect(Limits.freeRunMinutes.contains(PanelDefaults.minutes), "the default length is one the policy accepts")
        // the boxes together: Live covers the foreground box, "Select all" ticks what is there and adds nothing
        let opened = PanelBoxes(foreground: false, live: true, free: true)
        try expect(opened.foregroundShown && !opened.foregroundIsChoice && opened.allShown, "apps named: it opens with everything ticked, nothing left to select")
        let whole = PanelBoxes(foreground: false, live: true, free: false)
        try expect(!whole.allShown && whole.selectingAll == PanelBoxes(foreground: true, live: true, free: true), "no app named: one click ticks the rest")
        let background = PanelBoxes(foreground: false, live: false, free: true)
        try expect(!background.foregroundShown && background.foregroundIsChoice && !background.allShown, "Live unticked: the foreground box is a choice again, and off")
        let stranger = PanelBoxes(foreground: false, live: false, free: nil)
        try expect(stranger.selectingAll == PanelBoxes(foreground: true, live: true, free: nil), "an unverified AI gets no \"don't ask\" from it")
        try expect(PanelDefaults.offersSelectAll(liveAsked: true, verified: true) && !PanelDefaults.offersSelectAll(liveAsked: true, verified: false)
                   && !PanelDefaults.offersSelectAll(liveAsked: false, verified: true), "Select all: only for a live request of a verified AI")
        for s in [PanelStrings.en, PanelStrings.zhHant] {
            try expect(!s.liveNote.contains(s.everyStepNote), "\"every step asks\" is not said beside a ticked \"don't ask each step\"")
        }
        // the ticks are only how the window opens: a request that never asked for live gets neither, whatever comes back
        let rig = Rig()
        rig.broker.live = FakeLive()
        let r = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.TextEdit"], "reason": "test"]), caller: callerIn(paneA))
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no approval") }
        try expect(rig.policy.session(for: paneA) == nil, "no session before the person's answer")
        rig.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: PanelDefaults.minutes))
        let s = rig.policy.session(for: paneA)
        try expect(s?.live == false && s?.freeRun == false, "live not asked: neither live nor a free run")
    }

    /// A task in a web page (two clicks and some typing) after one Allow with the window's own defaults: no more windows
    /// until the step that makes the new key, which asks.
    static func testOneAllowForABrowserTask() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, minutes: PanelDefaults.minutes)
        let windows = rig.services.presented.count
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        func step(_ tool: String, _ args: [String: Any]) throws -> Reply {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            return rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
        }
        fake.hit = HitInfo(role: "AXLink", title: "Developer settings", pid: 505, bundleID: "com.google.Chrome")
        try expect(try step("click", ["x": 400, "y": 300]).status == "done", "a link")
        fake.hit = HitInfo(role: "AXTextField", title: "Note", pid: 505, bundleID: "com.google.Chrome")
        try expect(try step("click", ["x": 400, "y": 300]).status == "done", "a field")
        fake.focusedHit = fake.hit
        try expect(try step("type", ["text": "release job"]).status == "done", "typing")
        try expect(rig.services.presented.count == windows, "no window for any of them")
        fake.hit = HitInfo(role: "AXButton", title: "Regenerate token", pid: 505, bundleID: "com.google.Chrome")
        try expect(try step("click", ["x": 400, "y": 300]).status == "waiting_for_person", "voiding the old key asks")
        try expect(rig.services.presented.count == windows + 1, "with one window")
    }

    /// Enter in a web page during a free run: asks in a multi-line box, a message box or an unreadable focus; runs in a
    /// search field, the address bar and a form's one-line field.
    static func testFreeRunEnterInWebPage() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        func enter(_ tool: String, _ args: [String: Any], in focus: HitInfo?, app: String = "com.google.Chrome") throws -> String {
            fake.front = RunningApp(name: "Front", bundleID: app, pid: 505, active: true)
            fake.focusedHit = focus
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            if r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String {
                try expect(fake.performed.count == before, "nothing posted before the answer")
                rig.services.results[id]?(.deny)
                _ = rig.settle(callerIn(paneA), id)
            }
            return r.status
        }
        func field(_ role: String, _ title: String = "", _ subrole: String = "") -> HitInfo {
            HitInfo(role: role, title: title, pid: 505, bundleID: "com.google.Chrome", subrole: subrole)
        }
        let asks: [(String, HitInfo?)] = [
            ("a multi-line box", field("AXTextArea")), ("a mail body", field("AXTextArea", "Message Body")),
            ("a focus that cannot be read", nil), ("a page with no field focused", field("AXWebArea", "Inbox")), ("a group", field("AXGroup")),
            ("a one-line message box", field("AXTextField", "Type a message")), ("a message box with a search word", field("AXTextField", "Reply to Finder team")),
            ("a message box with search in it", field("AXTextField", "Message #research")), ("一行的留言欄", field("AXTextField", "輸入留言")),
        ]
        for (label, focus) in asks {
            for keys in ["return", "enter", "cmd+return", "ctrl+enter"] {
                try expect(try enter("key", ["keys": keys], in: focus) == "waiting_for_person", "\(keys) in \(label) asks")
            }
            try expect(try enter("type", ["text": "hello\n"], in: focus) == "waiting_for_person", "a typed line break in \(label) asks")
            // a field that is read takes text and a Tab; where the focus is not known, both ask (LiveRules.cannotRead)
            let known = LiveRules.textEntry.contains(focus?.role ?? "") ? "done" : "waiting_for_person"
            try expect(try enter("type", ["text": "hello"], in: focus) == known, "plain typing in \(label): \(known)")
            try expect(try enter("key", ["keys": "tab"], in: focus) == known, "Tab in \(label): \(known)")
        }
        let runs: [(String, HitInfo)] = [
            ("the address bar", field("AXTextField", "Address and search bar")), ("a search field", field("AXTextField", "Search", "AXSearchField")),
            ("a combo box", field("AXComboBox", "Search")),
            ("a form's field", field("AXTextField", "Note")),
        ]
        for (label, focus) in runs {
            try expect(try enter("key", ["keys": "return"], in: focus) == "done", "Enter in \(label) runs")
            try expect(try enter("type", ["text": "github.com\n"], in: focus) == "done", "a typed line break in \(label) runs")
            try expect(try enter("type", ["text": "github.com\r\n"], in: focus) == "done", "CR LF at the end in \(label) runs")
            // the rest of the text lands where nobody looked: a Tab, or a break before the end
            for text in ["a\tb", "a\thello\n", "a\nb", "a\n\n", "a\r\nb", "a\u{2028}b"] {
                try expect(try enter("type", ["text": text], in: focus) == "waiting_for_person", "\(text.debugDescription) in \(label) asks")
            }
        }
        // A focused link: Enter presses it and its name decides; typed text on it asks, letters can be the page's shortcuts (12/24 review).
        let link = field("AXLink", "Developer settings")
        try expect(try enter("key", ["keys": "return"], in: link) == "done", "Enter on a focused link runs")
        for text in ["github.com\n", "\n", "e"] {
            try expect(try enter("type", ["text": text], in: link) == "waiting_for_person", "typing \(text.debugDescription) on a focused link asks")
        }
        try expect(try enter("type", ["text": "hello\r\n"], in: field("AXTextArea")) == "waiting_for_person", "CR LF is Enter too")
        try expect(try enter("key", ["keys": "cmd+return"], in: field("AXTextField", "Note")) == "waiting_for_person", "cmd+Enter asks everywhere")
        try expect(try enter("type", ["text": "\n"], in: field("AXButton", "Send")) == "waiting_for_person", "a typed line break on a focused Send button asks")
        // the rule is for browsers: TextEdit's own multi-line text does not ask
        let doc = HitInfo(role: "AXTextArea", title: "", pid: 505, bundleID: "com.apple.TextEdit")
        try expect(try enter("type", ["text": "a\nb"], in: doc, app: "com.apple.TextEdit") == "done", "a line break in TextEdit runs")
    }

    /// Making a key or a token asks during a free run, the first time as well as when it is replaced.
    static func testFreeRunMakingAKey() throws {
        for t in ["Generate token", "Create key", "Create new secret key", "New API key", "Add SSH key", "Rotate credentials", "建立金鑰", "新增權杖",
                  "產生 token", "建立 API key", "新增憑證", "创建密钥", "トークンを生成"] {
            try expect(LiveRules.titleMakesKey(role: "AXButton", title: t), "\(t) makes a key")
            try expect(LiveRules.tier(action: .coordinate, category: .browser, role: "AXButton", title: t, keys: nil, commit: false, verified: true, free: true) == .L3,
                       "\(t) asks in a free run")
        }
        for t in ["Tokens", "Keyboard shortcuts", "Create keyboard", "New repository", "Personal access tokens", "權杖", "新增檔案", "Generate report", "", "Note"] {
            try expect(!LiveRules.titleMakesKey(role: "AXButton", title: t), "\(t) does not")
        }
        try expect(!LiveRules.titleMakesKey(role: "AXPopUpButton", title: "Generate new token") && LiveRules.titleMakesKey(role: "AXMenuItem", title: "Generate new token (classic)"),
                   "opening the menu makes nothing; its item may")
        try expect(!LiveRules.titleMakesKey(role: "AXButton", title: nil), "no title: as before, not asked")
        // the tier goes by names only; a page's button without one asks through LiveRules.cannotRead
        try expect(LiveRules.tier(action: .coordinate, category: .browser, role: "AXButton", title: "", keys: nil, commit: false, verified: true, free: true) == .L2F, "no name, no tier of its own")
    }

    /// "Don't ask each step" covers the apps the window listed; none listed is the whole computer, and the window says so.
    static func testFreeRunScope() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, apps: ["com.google.Chrome"])
        func click(_ app: String, _ title: String = "Next", in rig: Rig, _ fake: FakeLive) throws -> Reply {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 505, bundleID: app)
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
            return r
        }
        try expect(try click("com.google.Chrome", in: rig, fake).status == "done", "the listed app runs")
        try expect(try click("com.google.chrome", in: rig, fake).status == "done", "whatever the case of its id")
        for app in ["com.apple.Safari", "com.apple.finder", "com.apple.TextEdit", "com.google.Chrome.helper", "com.apple.dock"] {
            try expect(try click(app, in: rig, fake).status == "waiting_for_person", "\(app) is not listed: asks")
            let m = rig.services.presented.last?.model
            try expect(m?.actionLines.contains { $0.warn && $0.text == m?.strings.outsideApps } == true, "and says why")
        }
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        try expect(rig.broker.handle(line: req("open", ["app": "com.apple.TextEdit", "seq": seq]), caller: callerIn(paneA)).status == "waiting_for_person", "opening another app asks")
        // the windows
        let listed = rig.services.presented[0].model
        try expect(!listed.factLines.contains { $0.contains(listed.strings.wholeComputer) }, "a listed app: no whole computer line")
        let all = Rig()
        let afake = FakeLive()
        all.grantFree(callerIn(paneA), live: afake)
        let m = all.services.presented[0].model
        try expect(m.factEntries.contains { $0.warn && $0.text.contains(m.strings.wholeComputer) }, "none listed: the window says the whole computer, in red")
        try expect(try click("com.apple.finder", in: all, afake).status == "done", "and every app runs")
        try expect(PanelStrings.zhHant.wholeComputer == "沒有指定 App：範圍是整台電腦" && !m.factLines.contains { $0.contains("Finder") }, "in Chinese too, and no app is made up")
        // left out altogether is the same; a request that is not live must name its apps
        let r3 = Rig()
        r3.broker.live = FakeLive()
        try expect(r3.broker.handle(line: req("session_request", ["reason": "x", "live": true]), caller: callerIn(paneA)).status == "waiting_for_person", "live, apps left out")
        let r4 = Rig()
        try expect(r4.broker.handle(line: req("session_request", ["reason": "x"]), caller: callerIn(paneA)).status == "bad_args"
                   && r4.broker.handle(line: req("session_request", ["apps": [], "reason": "x"]), caller: callerIn(paneA)).status == "bad_args"
                   && r4.broker.handle(line: req("session_request", ["apps": "x", "live": true]), caller: callerIn(paneA)).status == "bad_args", "else bad_args")
    }

    static func freeAsks(_ category: Category, _ role: String, _ title: String, keys: String? = nil) -> Bool {
        LiveRules.tier(action: keys == nil ? .coordinate : .key, category: category, role: role, title: title, keys: keys, commit: false,
                       verified: true, free: true) == .L3
    }

    static func testFreeRunConsentAndSharing() throws {
        for t in ["Allow", "Don't Allow", "Grant access", "允許", "同意", "Invite member", "Make public", "Merge pull request", "Deploy", "設為公開", "邀請成員", "合併", "部署"] {
            try expect(freeAsks(.browser, "AXButton", t), "\(t) button asks")
            try expect(freeAsks(.general, "AXButton", t), "\(t) button asks in any app")
        }
        for t in ["How to allow pop-ups", "Merge requests", "Deploy notes", "同意條款全文"] {
            try expect(!freeAsks(.browser, "AXLink", t) && !freeAsks(.browser, "AXStaticText", t), "\(t) as a link or text runs")
        }
        for t in ["Disallowed list", "Merged", "Deployments", "Next", "Continue", "Create", "確認", "建立", "Save", "儲存"] {
            try expect(!freeAsks(.browser, "AXButton", t), "\(t) button runs")
        }
        // macOS's own questions and the apps that run commands ask whatever the button says
        for id in ["com.apple.UserNotificationCenter", "com.apple.coreservices.uiagent", "com.apple.CoreServicesUIAgent", "org.jkiss.dbeaver.core.product",
                   "com.google.android.studio", "com.google.antigravity", "com.neo4j.neo4j-desktop-2", "com.anysphere.sand", "com.meta.endo"] {
            try expect(freeAsks(LiveRules.category(bundleID: id), "AXButton", "OK"), "\(id) asks at every step")
        }
        for k in ["cmd+shift+d", "shift+cmd+D", "command+shift+d", "\u{2318}+shift+d"] { try expect(freeAsks(.communication, "", "", keys: k), "\(k) in Mail sends") }
        try expect(!freeAsks(.communication, "", "", keys: "cmd+d") && !freeAsks(.browser, "", "", keys: "cmd+shift+d"), "only that one, only there")
    }

    static func testFreeRunInputs() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        fake.bundles[505] = "com.google.Chrome"
        func go(_ tool: String, _ args: [String: Any], _ focus: HitInfo?) throws -> String {
            fake.focusedHit = focus
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
            return r.status == "done" || r.status == "waiting_for_person" ? r.status : "\(r.status) \(r.error ?? "")"
        }
        func field(_ title: String, _ subrole: String = "", value: String = "", role: String = "AXTextField") -> HitInfo {
            HitInfo(role: role, title: title, pid: 505, bundleID: "com.google.Chrome", subrole: subrole, valueHead: value)
        }
        let secret = field("New password", "AXSecureTextField"), bar = field("Address and search bar")
        try expect(try go("type", ["text": "x"], secret) == "waiting_for_person", "typing a password asks")
        for k in ["a", "cmd+v", "delete"] { try expect(try go("key", ["keys": k], secret) == "waiting_for_person", "\(k) in a password field asks") }
        for k in ["tab", "return", "escape"] { try expect(try go("key", ["keys": k], secret) == "done", "\(k) in a password field runs") }
        fake.elems = [LiveElement(role: "AXTextField", title: "Password", value: "", frame: CGRect(x: 80, y: 30, width: 200, height: 22), pid: 505, ref: NSObject(), subrole: "AXSecureTextField"),
                      LiveElement(role: "AXTextField", title: "Name", value: "", frame: CGRect(x: 80, y: 60, width: 200, height: 22), pid: 505, ref: NSObject())]
        try expect(try go("set_text", ["element": 1, "text": "x"], nil) == "waiting_for_person", "putting a password in asks")
        try expect(try go("set_text", ["element": 2, "text": "x"], secret) == "done", "another field runs, wherever the caret is")
        let put = try go("set_text", ["element": 2, "text": "javascript:alert(1)"], nil)
        try expect(put == "waiting_for_person", "a script address put in asks: \(put)")
        for t in ["javascript:alert(1)", " JavaScript:alert(1)", "data:text/html,<b>x</b>"] {
            try expect(try go("type", ["text": t], bar) == "waiting_for_person", "\(t.debugDescription) in the address bar asks")
        }
        // a control character in it: `type` refuses it (a key is no text), and put in it is still the address that runs code
        try expect(try go("type", ["text": "java\u{01}script:x"], bar).hasPrefix("bad_args"), "a control character is not typed")
        try expect(try go("set_text", ["element": 2, "text": "java\u{01}script:x"], nil) == "waiting_for_person" && LiveRules.isScriptURL("java\u{01}script:x"),
                   "put in with a control character it asks")
        try expect(try go("type", ["text": "script:alert(1)"], field("Address and search bar", value: "java")) == "waiting_for_person", "typed in two parts")
        try expect(try go("key", ["keys": "return"], field("Address and search bar", value: "javascript:alert(1)")) == "waiting_for_person", "Enter on one already there")
        try expect(try go("type", ["text": "github.com/settings\n"], bar) == "done", "a normal address runs")
        try expect(try go("type", ["text": "Data: five rows"], field("Notes", role: "AXTextArea")) == "done", "the word in running text is no address")
        for k in ["cmd+option+i", "cmd+alt+j", "f12", "cmd+shift+c", "option+cmd+k"] { try expect(try go("key", ["keys": k], bar) == "waiting_for_person", "\(k) opens the developer tools") }
        for k in ["cmd+v", "cmd+shift+v", "cmd+option+shift+v"] { try expect(try go("key", ["keys": k], bar) == "waiting_for_person", "\(k) in a browser asks") }
        for t in ["Paste", "Paste and Match Style", "貼上", "貼上並符合樣式"] {
            try expect(freeAsks(.browser, "AXMenuItem", t) && !freeAsks(.general, "AXMenuItem", t) && !freeAsks(.browser, "AXLink", t), "\(t) in a browser's menu")
        }
        try expect(!freeAsks(.general, "", "", keys: "cmd+v"), "a paste elsewhere runs")
        for k in ["cmd+c", "cmd+t", "cmd+l", "cmd+shift+t", "f5"] { try expect(try go("key", ["keys": k], bar) == "done", "\(k) runs") }
        try expect(freeAsks(.browser, "AXMenuItem", "Developer Tools") && freeAsks(.browser, "AXMenuItem", "檢查") && !freeAsks(.browser, "AXLink", "檢查報告"), "from the menu too")
    }

    /// `type` takes visible characters, Tab and line breaks. Any other control character, and the characters AppKit reads as function
    /// keys (U+F700 to U+F8FF: the arrows, F1 to F35, Delete ...), are refused before anything is asked or posted: a key goes through
    /// mac_key and its questions (12/24 review: the F12 character went into a Chrome field unasked, while key f12 asks).
    static func testTypeRefusesKeyCharacters() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        fake.bundles[505] = "com.google.Chrome"
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Search", pid: 505, bundleID: "com.google.Chrome")
        func go(_ text: String) throws -> Reply {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let r = rig.broker.handle(line: req("type", ["text": text, "seq": seq]), caller: callerIn(paneA))
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
            return r
        }
        func hex(_ v: UInt32) -> String { "U+" + String(v, radix: 16, uppercase: true) }
        var bad: [String] = []
        for v: UInt32 in [0x00, 0x01, 0x03, 0x07, 0x08, 0x0B, 0x0C, 0x1B, 0x1F, 0x7F, 0x80, 0x85, 0x9F, 0xF700, 0xF704, 0xF70F, 0xF728, 0xF8FF] {
            let c = String(Character(Unicode.Scalar(v)!))
            for text in [c, "abc" + c + "def", "line\n" + c] {
                let before = fake.performed.count, asked = rig.services.presented.count
                let r = try go(text)
                if r.status != "bad_args" || !(r.error ?? "").contains("mac_key") || fake.performed.count != before || rig.services.presented.count != asked {
                    bad.append("\(hex(v)) in \(text.unicodeScalars.count) characters: \(r.status) \(r.error ?? "")")
                }
            }
        }
        // what stays: visible characters, Tab, the line breaks, and the characters right outside the refused ranges
        for text in ["weather", "a\tb", "\t", "a\nb", "a\rb", "a\r\nb", "\n", "\r\n", "中文 テキスト", "e\u{301}", "👩‍💻", " ", "~", "\u{A0}",
                     "\u{F6FF}", "\u{F900}", "\u{2028}", "\u{200B}"] {
            let r = try go(text)
            if r.status == "bad_args" { bad.append("\(text.debugDescription) is refused: \(r.error ?? "")") }
        }
        try expect(bad.isEmpty, bad.joined(separator: "; "))
    }

    /// The samples are put together here, so no key-like string stands in the source.
    static func testSecretsAsk() throws {
        let long = String(repeating: "A1b2", count: 10)
        let keys = ["github" + "_pat_" + long, "gh" + "p_" + long, "gh" + "s_" + long, "sk" + "-" + long, "sk" + "-proj-" + long, "xox" + "b-" + long, "AK" + "IA" + "ABCDEFGHIJKLMNOP",
                    "AI" + "za" + long, "ey" + "J" + long + "." + long, "-----BEGIN " + "RSA PRIVATE KEY-----"]
        for k in keys {
            let name = String(k.prefix(8))
            for t in [k, "token: " + k, "https://example.com/?t=" + k, "https://example.com/?next=%2Fa%3Ft%3D" + k, "\n" + k + "\n"] { try expect(LiveRules.looksLikeSecret(t), "\(name) is seen") }
        }
        for t in ["task-management-overview-notes", "sk-short", "eyJ", "risk-assessment-and-overview", "hello world", "https://example.com/desk-lamps-and-other-things", "task_test_environment", "", "ghp_"] {
            try expect(!LiveRules.looksLikeSecret(t), "\(t.prefix(20)) is not one")
        }
        try expect(!LiveRules.looksLikeSecret(nil), "nothing typed")
        let words = "-word-word-word-word"
        try expect(LiveRules.looksLikeSecret("https://example.com/?u=%3Dsk" + words) && !LiveRules.looksLikeSecret("https://example.com/desk" + words), "a short start counts after a %-escape, not inside a word")
        for k in keys { try expect(LiveRules.looksLikeSecret("abc9" + k), "\(k.prefix(8)) right after a letter or a digit") }
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.elems = [LiveElement(role: "AXTextArea", title: "Notes", value: "", frame: CGRect(x: 80, y: 30, width: 200, height: 22), pid: 505, ref: NSObject())]
        for (app, role) in [("com.google.Chrome", "AXTextField"), ("com.apple.TextEdit", "AXTextArea"), ("com.tinyspeck.slackmacgap", "AXTextArea")] {
            fake.front = RunningApp(name: "Front", bundleID: app, pid: 505, active: true)
            fake.bundles[505] = app
            fake.focusedHit = HitInfo(role: role, title: "", pid: 505, bundleID: app)
            for (tool, extra) in [("type", [:]), ("set_text", ["element": 1])] as [(String, [String: Any])] {
                for (text, want) in [("my key " + keys[1], "waiting_for_person"), ("plain words", "done")] {
                    guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
                    let r = rig.broker.handle(line: req(tool, extra.merging(["text": text, "seq": seq]) { a, _ in a }), caller: callerIn(paneA))
                    try expect(r.status == want, "\(tool) in \(app): \(want), got \(r.status)")
                    if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
                }
            }
        }
    }

    static func testConsentPage() throws {
        for u in ["https://accounts.google.com/signin/oauth/consent?x=1", "https://github.com/login/oauth/authorize?client_id=1", "https://github.com/login/device",
                  "https://login.microsoftonline.com/common/oauth2/v2.0/authorize", "https://login.live.com/oauth20_authorize.srf"] {
            try expect(LiveRules.isConsentPage(u), "\(u) is one")
        }
        for u in ["https://github.com/settings/tokens", "https://accounts.google.com.example.com/signin/oauth", "http://accounts.google.com/", "https://example.com/?u=accounts.google.com", "", "about:blank"] {
            try expect(!LiveRules.isConsentPage(u), "\(u) is not")
        }
        for t in ["Continue", "Continue as Alex", "Accept", "繼續", "接受", "继续"] { try expect(LiveRules.continues(role: "AXButton", title: t), "\(t) is looked up") }
        for t in ["Next", "Discontinued", "取消", ""] { try expect(!LiveRules.continues(role: "AXButton", title: t), "\(t) is not") }
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        fake.elems = [LiveElement(role: "AXButton", title: "Continue", value: "", frame: CGRect(x: 80, y: 30, width: 200, height: 22), pid: 505, ref: NSObject())]
        for consent in [true, false] {
            let b = HitInfo(role: "AXButton", title: "Continue", pid: 505, bundleID: "com.google.Chrome", consent: consent)
            fake.hit = b; fake.focusedHit = b; fake.consentPage = consent
            for (tool, args) in [("click", ["x": 400, "y": 300]), ("press", ["element": 1]), ("key", ["keys": "return"])] as [(String, [String: Any])] {
                guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
                let r = rig.broker.handle(line: req(tool, args.merging(["seq": seq]) { a, _ in a }), caller: callerIn(paneA))
                try expect(r.status == (consent ? "waiting_for_person" : "done"), "\(tool) Continue, sign-in page \(consent): \(r.status)")
                if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
            }
        }
    }

    static func testAllowTitle() throws {
        let zh = PanelStrings.zhHant, en = PanelStrings.en
        try expect(zh.allowTitle(live: true, free: true, minutes: 30) == "允許 30 分鐘，不逐步問", "the default")
        try expect(zh.allowTitle(live: true, free: true, minutes: 120) == "允許 120 分鐘，不逐步問", "another length")
        try expect(zh.allowTitle(live: true, free: false, minutes: 120) == "允許 15 分鐘，逐步問", "asking at each step lasts the plain time")
        try expect(zh.allowTitle(live: false, free: true, minutes: 60) == "允許 15 分鐘", "without Live the second box gives nothing")
        try expect(zh.allowTitle(live: true, free: true, minutes: 30, namedApps: false) == "允許整台電腦 30 分鐘，不逐步問", "no app named, ticked by the person")
        try expect(zh.allowTitle(live: true, free: false, minutes: 30, namedApps: false) == "允許 15 分鐘，逐步問", "no app named, as it opens")
        try expect(en.allowTitle(live: true, free: true, minutes: 30) == "Allow for 30 min, without asking each step", "in English")
        try expect(TimeInterval(PanelStrings.plainMinutes * 60) == Limits().sessionTTL, "the plain time is the policy's")
    }

    static func testPressedElement() throws {
        func n(_ role: String, _ title: String = "", text: String = "", sub: String = "") -> AXNodeInfo { AXNodeInfo(role: role, title: title, subrole: sub, text: text) }
        let inner = LiveRules.pressed([n("AXStaticText", text: "Delete"), n("AXGroup"), n("AXButton", "Delete")])
        try expect(inner.role == "AXButton" && inner.title == "Delete" && !inner.fromText, "the text in a button is the button: \(inner)")
        let nameless = LiveRules.pressed([n("AXStaticText", text: " Delete "), n("AXButton")])
        try expect(nameless.role == "AXButton" && nameless.title == "Delete", "a button that does not say its name takes its text's")
        let plain = LiveRules.pressed([n("AXStaticText", text: "Delete"), n("AXGroup"), n("AXGroup")])
        try expect(plain.role == "AXStaticText" && plain.title == "Delete" && plain.fromText, "no button around it: its own short text")
        let long = LiveRules.pressed([n("AXStaticText", text: String(repeating: "send and delete ", count: 5)), n("AXGroup")])
        try expect(long.title.isEmpty, "a paragraph is not a label")
        let typed = LiveRules.pressed([n("AXStaticText", text: "delete it all"), n("AXTextArea", "Message Body")])
        try expect(typed.role == "AXTextArea" && typed.title == "Message Body", "text in a field is the field, not what was typed there")
        let namelessField = LiveRules.pressed([n("AXStaticText", text: "my words"), n("AXTextArea")])
        try expect(namelessField.role == "AXTextArea" && namelessField.title.isEmpty, "a nameless field stays nameless")
        let icon = LiveRules.pressed([n("AXImage"), n("AXButton")])
        try expect(icon.role == "AXButton" && icon.title.isEmpty, "an icon button without a name has none")
        try expect(LiveRules.pressed([]).role.isEmpty, "nothing read")
        try expect(inner.inner.isEmpty && nameless.inner.isEmpty && namelessField.inner.isEmpty && typed.inner.isEmpty, "one name, or a field: nothing under it")
        // a control's name does not hide a name inside it, nor the other way round
        for (chain, want) in [([n("AXImage", "Delete"), n("AXLink", "repo")], true), ([n("AXImage", "repo"), n("AXLink", "Delete")], true),
                              ([n("AXImage"), n("AXGroup", "Delete"), n("AXLink", "repo")], true), ([n("AXStaticText", text: "Delete"), n("AXButton", "repo")], true),
                              ([n("AXImage", "star"), n("AXLink", "repo")], false)] {
            let h = LiveRules.pressed(chain)
            for free in [true, false] {
                let t = LiveRules.tier(action: .coordinate, category: .general, hit: HitInfo(role: h.role, title: h.title, pid: 1, bundleID: nil, inner: h.inner),
                                       keys: nil, commit: false, verified: true, free: free)
                try expect((t == .L3) == want, "\(chain.map { $0.title + $0.text }) free \(free): \(t)")
            }
        }
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        for (names, want) in [(["Delete"], "waiting_for_person"), (["star"], "done")] {
            fake.hit = HitInfo(role: "AXLink", title: "repo", pid: 505, bundleID: "com.google.Chrome", inner: names)
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
            try expect(r.status == want, "a click on \(names) in the link repo: \(r.status)")
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        }
        try expect(freeAsks(.browser, inner.role, inner.title) && freeAsks(.browser, plain.role, plain.title), "both ask")
    }

    static func testAuditTarget() throws {
        let dir = NSTemporaryDirectory() + "sf-audit-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        func go(_ tool: String, _ args: [String: Any]) throws -> Reply {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            return rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
        }
        fake.hit = HitInfo(role: "AXButton", title: "Next " + String(repeating: "long ", count: 20), pid: 505, bundleID: "com.google.Chrome")
        _ = try go("click", ["x": 400, "y": 300])
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Note", pid: 505, bundleID: "com.google.Chrome", valueHead: "SEENVALUE")
        _ = try go("type", ["text": "TYPEDWORDS"])
        fake.hit = HitInfo(role: "AXStaticText", title: "BARETEXT", pid: 505, bundleID: "com.google.Chrome", fromText: true)
        _ = try go("click", ["x": 400, "y": 300])
        fake.hit = HitInfo(role: "AXButton", title: "Delete repository", pid: 505, bundleID: "com.google.Chrome")
        let r = try go("click", ["x": 400, "y": 300])
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
        rig.services.results[id]?(.allow(foreground: false))
        _ = rig.settle(callerIn(paneA), id)
        let name = try FileManager.default.contentsOfDirectory(atPath: dir).first { $0.hasSuffix(".jsonl") } ?? ""
        let text = try String(contentsOfFile: dir + "/" + name, encoding: .utf8)
        let lines = text.split(separator: "\n").map(String.init)
        let rows = lines.compactMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any] }
        let clicks = rows.filter { $0["tool"] as? String == "click" }
        try expect(clicks.count == 3 && clicks.allSatisfy { $0["app"] as? String == "com.google.Chrome" }, "every step has its app: \(clicks.count)")
        try expect((clicks[0]["title"] as? String)?.count == AuditTarget.titleLimit && clicks[0]["role"] as? String == "AXButton", "role, and the name cut short")
        try expect(clicks[1]["role"] as? String == "AXStaticText" && clicks[1]["title"] is NSNull, "a bare text: its role only")
        try expect(clicks[2]["title"] as? String == "Delete repository", "the step that asked")
        try expect(rows.contains { $0["tool"] as? String == "panel" && $0["tier"] as? String == "L3" && $0["title"] as? String == "Delete repository" }, "and the person's answer")
        let typed = rows.first { $0["tool"] as? String == "type" }
        try expect(typed?["title"] as? String == "Note" && typed?["app"] as? String == "com.google.Chrome", "typing names the field")
        for word in ["TYPEDWORDS", "SEENVALUE", "BARETEXT"] { try expect(!text.contains(word), "\(word) is never written") }
        try expect(ChainCheck.firstBreak(lines: lines) == nil, "the chain holds")
    }

    /// One Allow, five fields and Submit in Chrome: the person sees two windows.
    static func testFiveFieldForm() throws {
        for bySetText in [false, true] {
            let rig = Rig()
            let fake = FakeLive()
            rig.grantFree(callerIn(paneA), live: fake, minutes: PanelDefaults.minutes, apps: ["com.google.Chrome"])
            fake.bundles[505] = "com.google.Chrome"
            fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
            func go(_ tool: String, _ args: [String: Any]) throws -> String {
                guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
                var a = args; a["seq"] = seq
                let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
                return r.status == "done" || r.status == "waiting_for_person" ? r.status : "\(r.status) \(r.error ?? "")"
            }
            let names = ["Name", "Email", "Company", "Phone", "Notes"]
            fake.elems = names.enumerated().map { i, t in
                LiveElement(role: t == "Notes" ? "AXTextArea" : "AXTextField", title: t, value: "", frame: CGRect(x: 80, y: 30 * (i + 1), width: 200, height: 22), pid: 505, ref: NSObject())
            }
            for (i, t) in names.enumerated() {
                let f = HitInfo(role: t == "Notes" ? "AXTextArea" : "AXTextField", title: t, pid: 505, bundleID: "com.google.Chrome")
                if bySetText {
                    let r = try go("set_text", ["element": i + 1, "text": "value \(i)"])
                    try expect(r == "done", "set \(t): \(r)")
                } else {
                    fake.hit = f; fake.focusedHit = f
                    try expect(try go("click", ["x": 400, "y": 300]) == "done", "click \(t)")
                    try expect(try go("type", ["text": "value \(i)"]) == "done", "type \(t)")
                }
            }
            try expect(rig.services.presented.count == 1, "so far only the first window: \(rig.services.presented.count)")
            fake.hit = HitInfo(role: "AXButton", title: "Submit", pid: 505, bundleID: "com.google.Chrome")
            try expect(try go("click", ["x": 400, "y": 300]) == "waiting_for_person", "Submit asks")
            try expect(rig.services.presented.count == 2, "two windows in all")
        }
    }

    static func testLiveRefusedWithoutLive() throws {
        let rig = Rig()
        rig.broker.live = FakeLive()
        let none = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        try expect(none.status == "no_session", "no session: \(none.status)")
        rig.grant(callerIn(paneA), foreground: true)
        for tool in ["look", "watch", "click", "type", "key", "press", "open"] {
            let r = rig.broker.handle(line: req(tool, ["x": 1, "y": 1, "seq": 1, "text": "a", "keys": "a", "element": 1,
                                                       "app": "com.apple.TextEdit"]), caller: callerIn(paneA))
            try expect(!r.ok && r.status == "not_live", "\(tool) in a plain session: \(r.status)")
        }
        let outside = rig.broker.handle(line: req("look"), caller: callerIn(nil))
        try expect(outside.status == "not_in_tab", "outside a tab: \(outside.status)")
    }

    static func testLiveLook() throws {
        let rig = Rig()
        let fake = FakeLive()
        fake.elems = [LiveElement(role: "AXButton", title: "OK", value: "", frame: CGRect(x: 800, y: 500, width: 100, height: 40),
                                  pid: 321, ref: NSObject())]
        rig.grantLive(callerIn(paneA), live: fake)
        let r = rig.broker.handle(line: req("look", ["ocr": true]), caller: callerIn(paneA))
        try expect(r.ok && r.status == "ok", "look: \(r.status)")
        let frame = r.result?["frame"] as? [String: Any]
        try expect(frame?["jpeg_b64"] as? String == Data([1, 2, 3]).base64EncodedString(), "jpeg in the reply")
        try expect(frame?["width"] as? Int == 1280 && frame?["height"] as? Int == 800, "frame size")
        let el = (r.result?["elements"] as? [[String: Any]])?.first
        // 1600x1000 points → 1280x800 frame: (800,500,100,40) → (640,400,80,32).
        try expect(el?["id"] as? Int == 1 && el?["x"] as? Int == 640 && el?["y"] as? Int == 400 && el?["w"] as? Int == 80,
                   "element mapped to frame pixels: \(String(describing: el))")
        let ocr = (r.result?["ocr"] as? [[String: Any]])?.first
        try expect(ocr?["text"] as? String == "hello" && ocr?["x"] as? Int == 128, "ocr mapped: \(String(describing: ocr))")
        fake.screenRecording = false
        let blind = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        try expect(blind.status == "no_frame", "no screen recording: \(blind.status)")
        // watch with nothing new: unchanged; with a new frame: ok.
        fake.screenRecording = true
        _ = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        let still = rig.broker.handle(line: req("watch", ["timeout": 1]), caller: callerIn(paneA))
        try expect(still.status == "unchanged", "watch without change: \(still.status)")
        fake.frame = FakeLive.makeFrame(seq: 2, shade: 200)
        let moved = rig.broker.handle(line: req("watch", ["timeout": 1]), caller: callerIn(paneA))
        try expect(moved.status == "ok" && (moved.result?["frame"] as? [String: Any])?["seq"] as? Int == 2, "watch sees the change")
    }

    static func testLiveStaleSeq() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        let noLook = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": 1]), caller: callerIn(paneA))
        try expect(noLook.status == "no_frame", "click before any look: \(noLook.status)")
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let wrong = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq + 5]), caller: callerIn(paneA))
        try expect(wrong.status == "stale_frame", "wrong seq: \(wrong.status)")
        rig.clock.t += 16
        let old = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
        try expect(old.status == "stale_frame", "old look: \(old.status)")
        try expect(fake.performed.isEmpty, "nothing posted")
    }

    static func testLivePlainClick() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let r = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: callerIn(paneA))
        try expect(r.ok && r.status == "done", "plain click in a general app: \(r.status) \(r.error ?? "")")
        try expect(fake.performed == ["click"], "posted once: \(fake.performed)")
        let outside = rig.broker.handle(line: req("click", ["x": 5000, "y": 100, "seq": seq]), caller: callerIn(paneA))
        try expect(outside.status == "bad_args", "outside the frame: \(outside.status)")
    }

    static func testLiveUnverifiedAsks() throws {
        let rig = Rig()
        let fake = FakeLive()
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        guard let seq = rig.lookSeq(pi) else { throw TestFailure(message: "no seq") }
        for (tool, args) in [("click", ["x": 100, "y": 100, "seq": seq] as [String: Any]), ("key", ["keys": "a"]),
                             ("type", ["text": "hi"]), ("open", ["app": "com.apple.TextEdit"])] {
            let before = fake.performed.count
            var a = args
            if tool == "click", let s = rig.lookSeq(pi) { a["seq"] = s }
            let r = rig.broker.handle(line: req(tool, a), caller: pi)
            try expect(r.status == "waiting_for_person", "pi \(tool) must ask: \(r.status)")
            try expect(fake.performed.count == before, "pi \(tool) not posted before the click")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step id") }
            try expect(rig.services.presented.last?.model.kind == .action, "an action panel")
            rig.services.results[id]?(.allow(foreground: false))
            let w = rig.settle(pi, id)
            try expect(w.status == "approved", "after allow: \(w.status) \(w.error ?? "")")
            try expect(fake.performed.count == before + 1, "posted after the allow: \(fake.performed)")
        }
    }

    static func testLiveFrozen() throws {
        let rig = Rig()
        let fake = FakeLive()
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seqB = rig.lookSeq(pi), let seqA = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let step = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seqB]), caller: pi)
        try expect(step.status == "waiting_for_person", "pi step waits: \(step.status)")
        for (tool, args) in [("click", ["x": 100, "y": 100, "seq": seqA] as [String: Any]), ("key", ["keys": "return"]),
                             ("type", ["text": "x"]), ("press", ["element": 1, "seq": seqA])] {
            let r = rig.broker.handle(line: req(tool, args), caller: callerIn(paneA))
            try expect(r.status == "frozen", "\(tool) while a step waits: \(r.status)")
        }
        let read = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        try expect(read.status == "ok", "reads go on: \(read.status)")
        try expect(fake.performed.isEmpty, "nothing posted while frozen")
        let ask = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneA))
        try expect(ask.status == "busy", "no new session panel while a step waits: \(ask.status)")
    }

    /// A hand-over in tab B (the person may be typing a password): tab A's mouse and keyboard steps wait too.
    static func testLiveFrozenByHandoff() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard rig.grant(callerIn(paneB), foreground: false) != nil else { throw TestFailure(message: "no session B") }
        guard let seqA = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let h = handoff(rig, callerIn(paneB))
        try expect(h.status == "waiting_for_person", "B hands over: \(h.status)")
        for (tool, args) in [("click", ["x": 100, "y": 100, "seq": seqA] as [String: Any]), ("key", ["keys": "return"]),
                             ("type", ["text": "x"]), ("press", ["element": 1, "seq": seqA])] {
            let r = rig.broker.handle(line: req(tool, args), caller: callerIn(paneA))
            try expect(r.status == "frozen", "A \(tool) while B hands over: \(r.status)")
        }
        try expect(fake.performed.isEmpty, "nothing posted while any tab hands over")
        let read = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        try expect(read.status == "ok", "A's reads go on: \(read.status)")
    }

    static func testLiveWouldHitPanel() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        // Frame (640,400) → screen (800,500): inside the panel.
        fake.panels = [CGRect(x: 700, y: 450, width: 400, height: 300)]
        for tool in ["click", "drag", "scroll"] {
            let r = rig.broker.handle(line: req(tool, ["x": 640, "y": 400, "x2": 10, "y2": 10, "dy": 3, "seq": seq]),
                                      caller: callerIn(paneA))
            try expect(r.status == "would_hit_panel", "\(tool) onto a helper panel: \(r.status)")
        }
        try expect(fake.performed.isEmpty, "nothing posted onto a panel")
    }

    static func testLiveBlocked() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        for id in ["com.apple.systempreferences", "com.apple.Passwords", "com.1password.1password", "com.h2ocloud.shellframe",
                   "com.h2ocloud.shellframe.computer"] {
            fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 5, bundleID: id)
            let r = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
            try expect(r.status == "blocked_app", "\(id): \(r.status)")
            let o = rig.broker.handle(line: req("open", ["app": id]), caller: callerIn(paneA))
            try expect(o.status == "blocked_app", "open \(id): \(o.status)")
        }
        try expect(fake.performed.isEmpty, "nothing posted to a blocked app")
        try expect(!LiveRules.isBlocked(bundleID: "com.apple.TextEdit"), "TextEdit is fine")
    }

    /// Fail closed: a step whose target app cannot be told is refused, nothing is posted.
    static func testLiveUnknownApp() throws {
        try expect(LiveRules.isBlocked(bundleID: nil) && LiveRules.isBlocked(bundleID: ""), "no bundle id counts as blocked")
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 5, bundleID: nil)
        let c = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
        try expect(c.status == "app_unknown", "click on an app without a bundle id: \(c.status)")
        fake.hit = nil
        let c2 = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
        try expect(c2.status == "app_unknown", "click where nothing is hit: \(c2.status)")
        fake.front = nil
        for (tool, args) in [("type", ["text": "ls"] as [String: Any]), ("key", ["keys": "cmd+t"])] {
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "app_unknown", "\(tool) with no front app: \(r.status)")
        }
        fake.front = RunningApp(name: "", bundleID: "", pid: 9, active: true)
        let t = rig.broker.handle(line: req("type", ["text": "ls", "seq": seq]), caller: callerIn(paneA))
        try expect(t.status == "app_unknown", "type with an empty front bundle id: \(t.status)")
        try expect(fake.performed.isEmpty, "nothing posted when the app is unknown")
    }

    static func testLiveRemoteAndVPNBlocked() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        for id in ["com.microsoft.rdc.macos", "com.teamviewer.TeamViewer", "com.anydesk.anydeskmacos", "com.realvnc.vncviewer",
                   "com.cisco.secureclient.gui", "com.paloaltonetworks.GlobalProtect.client", "io.tailscale.ipn.macsys",
                   "com.wireguard.macos", "net.openvpn.connect.app", "com.fortinet.FortiClient"] {
            fake.hit = HitInfo(role: "AXButton", title: "Connect", pid: 5, bundleID: id)
            let r = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
            try expect(r.status == "blocked_app", "\(id): \(r.status)")
            let o = rig.broker.handle(line: req("open", ["app": id]), caller: callerIn(paneA))
            try expect(o.status == "blocked_app", "open \(id): \(o.status)")
        }
        try expect(fake.performed.isEmpty, "nothing posted to remote desktop or VPN clients")
    }

    /// The security review's open point: typing into Terminal was a plain L2 step. Now every step in a terminal,
    /// script tool, launcher, editor with a terminal or another AI app asks the person; TextEdit still does not.
    static func testLivePowerToolsAsk() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        func ask(_ tool: String, _ args: [String: Any], _ label: String) throws {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "waiting_for_person", "\(label) asks: \(r.status)")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step for \(label)") }
            try expect(fake.performed.isEmpty, "\(label): nothing posted before an answer")
            rig.services.results[id]?(.deny)
            _ = rig.settle(callerIn(paneA), id)
        }
        fake.front = RunningApp(name: "Terminal", bundleID: "com.apple.Terminal", pid: 400, active: true)
        try ask("type", ["text": "ls"], "type into Terminal")
        try ask("key", ["keys": "cmd+t"], "a key in Terminal")
        fake.front = RunningApp(name: "iTerm2", bundleID: "com.googlecode.iterm2", pid: 401, active: true)
        try ask("type", ["text": "whoami"], "type into iTerm2")
        for id in ["com.apple.ScriptEditor2", "com.apple.shortcuts", "com.microsoft.VSCode", "com.jetbrains.intellij",
                   "com.openai.chat", "com.anthropic.claudefordesktop", "com.apple.Spotlight", "com.raycast.macos"] {
            fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 402, bundleID: id)
            try ask("click", ["x": 10, "y": 10], "a click in \(id)")
        }
        try expect(LiveRules.category(bundleID: "com.apple.Terminal") == .powerTool, "Terminal is a power tool")
        try expect(LiveRules.category(bundleID: "com.apple.TextEdit") == .general, "TextEdit stays general")
        fake.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let t = rig.broker.handle(line: req("type", ["text": "hello", "seq": seq]), caller: callerIn(paneA))
        try expect(t.status == "done", "typing into TextEdit does not ask: \(t.status)")
    }

    /// 12/17 09:20: mac_open said done, the app stayed behind, and the next keys went elsewhere. Now open says front.
    static func testLiveOpenFront() throws {
        let rig = Rig()
        rig.broker.openFrontWait = 0
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        let a = rig.broker.handle(line: req("open", ["app": "com.apple.TextEdit", "seq": seq]), caller: callerIn(paneA))
        try expect(a.status == "done" && a.result?["front"] as? Bool == true, "in front: \(a.status) \(String(describing: a.result))")
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        let b = rig.broker.handle(line: req("open", ["app": "com.apple.TextEdit", "seq": seq]), caller: callerIn(paneA))
        try expect(b.status == "done" && b.result?["front"] as? Bool == false, "still behind: \(String(describing: b.result))")
        try expect(b.result?["front_app"] as? String == "com.google.Chrome", "names the app in front: \(String(describing: b.result))")
    }

    /// A step panel says in red when the key closes or deletes, and when the target is another app than the last step's.
    static func testLiveStepWarnings() throws {
        let rig = Rig()
        rig.services.names["com.apple.TextEdit"] = "TextEdit"
        rig.services.names["com.google.Chrome"] = "Google Chrome"
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
        let first = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
        try expect(first.status == "done", "a plain click in TextEdit runs: \(first.status)")
        fake.hit = HitInfo(role: "AXButton", title: "File", pid: 500, bundleID: "com.google.Chrome")
        guard let seq2 = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq2") }
        let c = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq2]), caller: callerIn(paneA))
        try expect(c.status == "waiting_for_person", "a browser step asks: \(c.status)")
        let lines = rig.services.presented.last?.model.actionLines ?? []
        try expect(lines.contains { $0.warn && $0.text.contains("TextEdit") && $0.text.contains("Google Chrome") },
                   "red line: the target changed app: \(lines.map { $0.text })")
        try expect(!lines.contains { $0.text == rig.services.presented.last?.model.strings.closeKeyWarn }, "a click is no close key")
        guard let id = c.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
        rig.services.results[id]?(.deny)
        _ = rig.settle(callerIn(paneA), id)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        guard let seq3 = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq3") }
        let k = rig.broker.handle(line: req("key", ["keys": "cmd+w", "seq": seq3]), caller: callerIn(paneA))
        try expect(k.status == "waiting_for_person", "cmd+w in a browser asks: \(k.status)")
        let m = rig.services.presented.last?.model
        let kl = m?.actionLines ?? []
        try expect(kl.contains { $0.warn && $0.text == m?.strings.closeKeyWarn }, "red line: closes or deletes: \(kl.map { $0.text })")
        try expect(!kl.contains { $0.text.contains("TextEdit") }, "same app as the last step: no change warning: \(kl.map { $0.text })")
        try expect(LiveRules.closesOrDeletes("cmd+q") && LiveRules.closesOrDeletes("cmd+delete") && !LiveRules.closesOrDeletes("cmd+t")
                   && !LiveRules.closesOrDeletes("w"), "close keys")
        guard let id2 = k.result?["approval_id"] as? String else { throw TestFailure(message: "no step 2") }
        rig.services.results[id2]?(.deny)
        _ = rig.settle(callerIn(paneA), id2)
        try expect(fake.performed.count == 1, "only the first click ran: \(fake.performed.count)")
    }

    /// The picture follows the front app's window, not the pointer (three displays on the company Mac).
    static func testLiveCaptureFollowsFrontWindow() throws {
        let screens = [CGRect(x: 0, y: 0, width: 2560, height: 1440), CGRect(x: 1090, y: 1440, width: 1470, height: 956),
                       CGRect(x: 2560, y: -226, width: 1080, height: 1920)]
        // The real list on the company Mac: the app owns 30-pt layer-0 strips on top of each display.
        let ws = [LiveWindow(pid: 9, layer: 0, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 2560, height: 30)),
                  LiveWindow(pid: 9, layer: 0, alpha: 1, bounds: CGRect(x: 1090, y: 1440, width: 1470, height: 33)),
                  LiveWindow(pid: 7, layer: 25, alpha: 1, bounds: CGRect(x: 0, y: 0, width: 2560, height: 30)),   // a menu bar
                  LiveWindow(pid: 9, layer: 0, alpha: 0, bounds: CGRect(x: 10, y: 10, width: 500, height: 500)),    // invisible
                  LiveWindow(pid: 9, layer: 0, alpha: 1, bounds: CGRect(x: 2700, y: 100, width: 600, height: 500)), // TextEdit
                  LiveWindow(pid: 9, layer: 0, alpha: 1, bounds: CGRect(x: 100, y: 100, width: 600, height: 500))]  // behind it
        let w = LiveRules.frontWindow(of: 9, in: ws)
        try expect(w == CGRect(x: 2700, y: 100, width: 600, height: 500), "the front visible normal window: \(String(describing: w))")
        try expect(LiveRules.frontWindow(of: 8, in: ws) == nil, "no window for another app")
        try expect(LiveRules.frontWindowState(of: 9, in: ws) == .on(w!), "on screen")
        try expect(LiveRules.frontWindowState(of: 8, in: ws) == .noWindow, "an app with no window")
        try expect(LiveRules.frontWindowState(of: nil, in: ws) == .unknown && LiveRules.frontWindowState(of: 9, in: []) == .unknown,
                   "no front app or no list: unknown")
        try expect(LiveRules.keysTypeAsIs(inputSourceType: kTISTypeKeyboardLayout as String), "a keyboard layout takes key events")
        try expect(!LiveRules.keysTypeAsIs(inputSourceType: kTISTypeKeyboardInputMode as String) && !LiveRules.keysTypeAsIs(inputSourceType: nil),
                   "an input method (Zhuyin) or an unknown source: text goes in directly")
        try expect(LiveRules.displayIndex(for: w!, displays: screens) == 2, "TextEdit's display is the third one")
        let straddles = CGRect(x: 2400, y: 100, width: 600, height: 400)   // 160 pt on the first, 440 on the third
        try expect(LiveRules.displayIndex(for: straddles, displays: screens) == 2, "most of the window wins")
        try expect(LiveRules.displayIndex(for: CGRect(x: -5000, y: 0, width: 10, height: 10), displays: screens) == nil, "off every display")
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        let r = rig.broker.handle(line: req("look"), caller: callerIn(paneA))
        let sc = r.result?["screen"] as? [String: Any]
        try expect(sc?["index"] as? Int == 1 && sc?["of"] as? Int == 2, "look says which screen of how many: \(String(describing: sc))")
    }

    /// Cannot see it, cannot type into it: type and key are refused when the front window is not in the last frame.
    static func testLiveKeysNeedVisibleWindow() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        let early = rig.broker.handle(line: req("type", ["text": "ls"]), caller: callerIn(paneA))
        try expect(early.status == "not_visible", "no look yet: \(early.status)")
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.frontWindow = .on(CGRect(x: 1700, y: 100, width: 600, height: 400))   // on the other display
        for (tool, args) in [("type", ["text": "hello"] as [String: Any]), ("key", ["keys": "cmd+n"])] {
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "not_visible", "\(tool) into a window on another display: \(r.status)")
        }
        fake.frontWindow = .unknown
        for (tool, args) in [("type", ["text": "hello"] as [String: Any]), ("key", ["keys": "cmd+n"])] {
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "not_visible", "\(tool) while the window cannot be told: \(r.status)")
        }
        try expect(fake.performed.isEmpty, "nothing typed while the window was out of sight")
        fake.frontWindow = .on(CGRect(x: 100, y: 100, width: 600, height: 400))
        let ok = rig.broker.handle(line: req("type", ["text": "hello", "seq": seq]), caller: callerIn(paneA))
        try expect(ok.status == "done", "a window in the frame: \(ok.status)")
    }

    /// M4: with no window on screen, keys are refused too (Finder keeps the desktop selection: cmd+delete would trash it;
    /// cmd+q quits). The menu bar is clicked instead.
    static func testLiveKeysRefusedWithNoWindow() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.frontWindow = .noWindow
        let t = rig.broker.handle(line: req("type", ["text": "hello", "seq": seq]), caller: callerIn(paneA))
        try expect(t.status == "not_visible", "no window: nothing to type into: \(t.status)")
        for keys in ["cmd+n", "cmd+delete", "cmd+q", "escape"] {
            let k = rig.broker.handle(line: req("key", ["keys": keys, "seq": seq]), caller: callerIn(paneA))
            try expect(k.status == "not_visible", "no window: \(keys) is refused: \(k.status)")
        }
        let c = rig.broker.handle(line: req("click", ["x": 10, "y": 5, "seq": seq]), caller: callerIn(paneA))
        try expect(c.status == "done", "a click (the menu bar) still goes: \(c.status)")
        try expect(fake.performed.count == 1, "only the click ran: \(fake.performed)")
    }

    /// e2e 4: the input source had changed by the time it was checked. Now the reply and the audit log say how text went in.
    static func testLiveTypeVia() throws {
        let dir = testDir("via")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        _ = rig.lookSeq(callerIn(paneA))
        let k = rig.broker.handle(line: req("type", ["text": "hello"]), caller: callerIn(paneA))
        try expect(k.status == "done" && k.result?["via"] as? String == "keys", "a keyboard layout: \(String(describing: k.result))")
        fake.keysOK = false
        let i = rig.broker.handle(line: req("type", ["text": "hello"]), caller: callerIn(paneA))
        try expect(i.status == "done" && i.result?["via"] as? String == "insert", "an input method: \(String(describing: i.result))")
        let c = rig.broker.handle(line: req("key", ["keys": "cmd+n"]), caller: callerIn(paneA))
        try expect(c.status == "done" && c.result?["via"] == nil, "a key has no via: \(String(describing: c.result))")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.first.flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        try expect(text.contains("\"done:via=keys:typed=in_field\"") && text.contains("\"done:via=insert:typed=in_field\""), "the audit log says how: \(text.suffix(400))")
        try expect(!text.contains("hello"), "never the text itself")
        // a step the person allows: the panel's log line and the wait result say it too
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        _ = rig.lookSeq(pi)
        let p = rig.broker.handle(line: req("type", ["text": "ls"]), caller: pi)
        guard let id = p.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(p.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        try expect((w.result?["action"] as? [String: Any])?["via"] as? String == "insert", "allowed step: \(String(describing: w.result))")
        let text2 = files.first.flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        try expect(text2.contains("approved:done:via=insert"), "the panel line says how")
    }

    /// e2e 4: OCR read the 1280-px menu bar wrong. The menu bar is in the element list (pressed by id), and menu items
    /// that close, quit, delete, trash or empty wait for the person with a red line, pressed or clicked.
    static func testLiveClosingMenuItemsAsk() throws {
        let rig = Rig()
        let fake = FakeLive()
        fake.elems = [LiveElement(role: "AXMenuBarItem", title: "檔案", value: "", frame: CGRect(x: 80, y: 0, width: 40, height: 24), pid: 321, ref: NSObject()),
                      LiveElement(role: "AXMenuItem", title: "新增", value: "", frame: CGRect(x: 80, y: 30, width: 200, height: 22), pid: 321, ref: NSObject()),
                      LiveElement(role: "AXMenuItem", title: "結束文字編輯", value: "", frame: CGRect(x: 80, y: 60, width: 200, height: 22), pid: 321, ref: NSObject())]
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let bar = rig.broker.handle(line: req("press", ["element": 1, "seq": seq, "after": false]), caller: callerIn(paneA))
        try expect(bar.status == "done", "the menu title: \(bar.status)")
        let new = rig.broker.handle(line: req("press", ["element": 2, "seq": seq, "after": false]), caller: callerIn(paneA))
        try expect(new.status == "done", "New: \(new.status)")
        let quit = rig.broker.handle(line: req("press", ["element": 3, "seq": seq]), caller: callerIn(paneA))
        try expect(quit.status == "waiting_for_person", "Quit TextEdit asks: \(quit.status)")
        let m = rig.services.presented.last?.model
        try expect(m?.actionLines.contains { $0.warn && $0.text == m?.strings.closeMenuWarn } == true, "red line: \(m?.actionLines.map { $0.text } ?? [])")
        if let id = quit.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        fake.hit = HitInfo(role: "AXMenuItem", title: "Move to Trash", pid: 321, bundleID: "com.apple.TextEdit")
        guard let seq2 = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq2") }
        let click = rig.broker.handle(line: req("click", ["x": 100, "y": 70, "seq": seq2]), caller: callerIn(paneA))
        try expect(click.status == "waiting_for_person", "clicking it at its place asks too: \(click.status)")
        if let id = click.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        for t in ["Close", "Quit Notes", "清空垃圾桶", "Empty Trash", "削除", "強制結束", "Erase…", "Reset Safari…", "重設",
                  "重置", "Uninstall", "解除安裝", "Sign Out", "Replace All", "全部取代", "Format Disk", "格式化"] {
            try expect(LiveRules.menuItemClosesOrDeletes(role: "AXMenuItem", title: t), "closes or deletes: \(t)")
        }
        for t in ["New", "新增", "Open…", "Save", "Copy", "Paste", "顯示方式"] {
            try expect(!LiveRules.menuItemClosesOrDeletes(role: "AXMenuItem", title: t), "an ordinary item: \(t)")
        }
        try expect(!LiveRules.menuItemClosesOrDeletes(role: "AXButton", title: "Close"), "a Close button in a window is not a menu item")
        try expect(fake.performed.count == 2, "only the menu title and New ran: \(fake.performed)")
    }

    static func testLiveSendAsks() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "Send", pid: 321, bundleID: "com.apple.TextEdit")
        let r = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: callerIn(paneA))
        try expect(r.status == "waiting_for_person", "a Send button asks: \(r.status)")
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
        let panel = rig.services.presented.last?.model
        try expect(panel?.actionImage == Data([9]), "the panel carries the helper's own picture")
        try expect(panel?.actionLines.contains { $0.text.contains("Send") } == true, "the panel names the target")
        rig.services.results[id]?(.deny)
        _ = rig.settle(callerIn(paneA), id)
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.google.Chrome")
        _ = rig.lookSeq(callerIn(paneA))
        guard let seq2 = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq2") }
        let b = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq2]), caller: callerIn(paneA))
        try expect(b.status == "waiting_for_person", "every step in a browser asks: \(b.status)")
        try expect(fake.performed.isEmpty, "nothing posted before an answer")
    }

    static func testLiveTypingEnterInChatAsks() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        _ = rig.lookSeq(callerIn(paneA))
        let plain = rig.broker.handle(line: req("type", ["text": "hello"]), caller: callerIn(paneA))
        try expect(plain.status == "done", "typing in TextEdit: \(plain.status)")
        let enter = rig.broker.handle(line: req("key", ["keys": "cmd+return"]), caller: callerIn(paneA))
        try expect(enter.status == "waiting_for_person", "cmd+return asks: \(enter.status)")
        if let id = enter.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        fake.front = RunningApp(name: "Messages", bundleID: "com.apple.MobileSMS", pid: 9, active: true)
        let chat = rig.broker.handle(line: req("type", ["text": "hi\n"]), caller: callerIn(paneA))
        try expect(chat.status == "waiting_for_person", "a line break in a chat app asks: \(chat.status)")
    }

    static func testLivePersonActive() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        _ = rig.lookSeq(callerIn(paneA))
        fake.input = 0.2
        fake.ownPost = 30
        let r = rig.broker.handle(line: req("type", ["text": "x"]), caller: callerIn(paneA))
        try expect(r.status == "person_active", "the person is typing: \(r.status)")
        // The helper's own events (posted just before the input reading) do not count as the person.
        fake.ownPost = 0.1
        let own = rig.broker.handle(line: req("type", ["text": "x"]), caller: callerIn(paneA))
        try expect(own.status == "done", "own events are not the person: \(own.status)")
    }

    /// M4 condition 3: the helper posts its events with its own pid, and the panels take only events with source pid 0.
    static func testOwnClickNotHardware() throws {
        let control = CGRect(x: 10, y: 10, width: 80, height: 24)
        let p = CGPoint(x: 20, y: 20)
        try expect(!HardwareClick.isGenuine(isLeftMouseUp: true, inThisPanel: true, age: 0.1, locationInWindow: p,
                                            controlFrameInWindow: control, sourcePid: Int64(getpid())),
                   "the helper's own posted click is not a hardware click")
        try expect(HardwareClick.isGenuine(isLeftMouseUp: true, inThisPanel: true, age: 0.1, locationInWindow: p,
                                           controlFrameInWindow: control, sourcePid: 0), "a hardware click is")
    }

    static func testLiveDeniedNeverRuns() throws {
        let rig = Rig()
        let fake = FakeLive()
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        _ = rig.lookSeq(pi)
        let r = rig.broker.handle(line: req("type", ["text": "rm -rf"]), caller: pi)
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(r.status)") }
        try expect(rig.services.presented.last?.model.actionLines.contains { $0.text.contains("rm -rf") && $0.warn } == true,
                   "the full text is on the panel, in red")
        rig.services.results[id]?(.deny)
        let w = rig.settle(pi, id)
        try expect(w.status == "denied" && fake.performed.isEmpty, "denied: \(w.status) \(fake.performed)")
        let other = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: callerIn(paneA))
        try expect(other.status == "not_your_approval", "another pane cannot wait on it: \(other.status)")
    }

    /// A step waits for the person and everything ends. By their stop (the stop key, a Stop button, by voice): denied, and it says
    /// that they stopped it. By a lock, sleep, ShellBot closing or the AI's own mac_stop: nobody answered. A late Allow does nothing.
    static func testStepWaitingWhenStopped() throws {
        let ends: [(String, String, (Rig, CallerInfo) -> Void)] = [
            ("the stop key", "denied", { r, _ in r.broker.endAll(reason: "stop_key", personDenied: true) }),
            ("the banner's Stop", "denied", { r, _ in r.broker.stopFromBanner() }),
            ("the badge's Stop", "denied", { r, _ in r.broker.endAll(reason: "grant_stop", personDenied: true) }),
            ("a stop by voice", "denied", { r, _ in _ = r.broker.handle(line: req("voice", ["action": "stop"]), caller: callerIn(nil)) }),
            ("the lock screen", "expired", { r, _ in r.broker.endAll(reason: "screen_locked", personDenied: false) }),
            ("sleep", "expired", { r, _ in r.broker.endAll(reason: "sleep", personDenied: false) }),
            ("ShellBot closing", "expired", { r, _ in r.broker.shellBotGone() }),
            ("mac_stop", "expired", { r, c in _ = r.broker.handle(line: req("stop"), caller: c) }),
        ]
        for (label, want, end) in ends {
            let rig = Rig()
            let fake = FakeLive()
            let pi = callerIn(paneB, ai: .pi)            // every step of a pi tab waits
            rig.grantLive(pi, live: fake)
            _ = rig.lookSeq(pi)
            guard let id = rig.broker.handle(line: req("type", ["text": "hello"]), caller: pi).result?["approval_id"] as? String else {
                throw TestFailure(message: "\(label): no step waits")
            }
            end(rig, pi)
            let w = rig.broker.handle(line: req("wait", ["approval_id": id]), caller: pi)
            try expect(!w.ok && w.status == want && rig.services.dismissed.contains(id), "a step waiting at \(label): \(want), its window closed: \(w.status)")
            try expect((w.result?["stopped"] as? Bool == true) == (want == "denied"), "\(label): marked as stopped only when the person did: \(String(describing: w.result))")
            try expect((w.result?["cancelled"] as? Bool == true) == (label == "mac_stop"), "\(label): marked as cancelled only when the AI did: \(String(describing: w.result))")
            rig.services.results[id]?(.allow(foreground: true))
            Thread.sleep(forTimeInterval: 0.05)
            try expect(fake.performed.isEmpty && rig.broker.handle(line: req("wait", ["approval_id": id]), caller: pi).status == want, "\(label): a late Allow does nothing")
        }
    }

    static func testLiveStreamLifecycle() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.broker.live = fake
        rig.grant(callerIn(paneA), foreground: true)
        try expect(!fake.streaming && !fake.banner, "a plain session does not stream")
        _ = rig.broker.handle(line: req("stop"), caller: callerIn(paneA))
        rig.grantLive(callerIn(paneA), live: fake)
        try expect(fake.streaming && fake.banner, "a live session streams, with the banner")
        _ = rig.broker.handle(line: req("stop"), caller: callerIn(paneA))
        try expect(!fake.streaming && !fake.banner, "stopped with the session")
        rig.grantLive(callerIn(paneA), live: fake)
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(!fake.streaming, "the stop key stops the stream")
    }

    static func testLiveCombos() throws {
        guard let a = LiveRules.parseCombo("cmd+shift+t") else { throw TestFailure(message: "cmd+shift+t") }
        try expect(a.0.contains(.maskCommand) && a.0.contains(.maskShift) && a.1 == CGKeyCode(0x11), "cmd+shift+t")
        try expect(LiveRules.parseCombo("return")?.1 == CGKeyCode(0x24), "return")
        try expect(LiveRules.parseCombo("cmd+") == nil || LiveRules.parseCombo("cmd+")?.1 == CGKeyCode(0x18), "cmd+ is plus or nil")
        try expect(LiveRules.parseCombo("cmd+a+b") == nil, "two keys")
        try expect(LiveRules.parseCombo("hyper+x") == nil, "unknown key")
    }

    static func testLiveMapping() throws {
        let d = CGRect(x: -1600, y: 0, width: 1600, height: 1000)
        let p = LiveRules.toScreen(x: 640, y: 400, frameW: 1280, frameH: 800, display: d)
        try expect(p == CGPoint(x: -800, y: 500), "second display on the left: \(String(describing: p))")
        try expect(LiveRules.toScreen(x: 1280, y: 10, frameW: 1280, frameH: 800, display: d) == nil, "x == width is outside")
        try expect(LiveRules.toScreen(x: -1, y: 10, frameW: 1280, frameH: 800, display: d) == nil, "negative is outside")
    }

    /// The parts of the real backend that need no permission: scaling, JPEG/PNG, the change thumbnail, the marked crop.
    static func testRealImageHelpers() throws {
        let w = 1728, h = 1117
        guard let ctx = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
        else { throw TestFailure(message: "context") }
        ctx.setFillColor(CGColor(red: 1, green: 1, blue: 1, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        ctx.setFillColor(CGColor(red: 0, green: 0, blue: 0, alpha: 1))
        ctx.fill(CGRect(x: 100, y: 100, width: 600, height: 300))
        guard let img = ctx.makeImage() else { throw TestFailure(message: "image") }
        let frame = LiveFrame(seq: 1, at: 0, image: img, display: CGRect(x: 0, y: 0, width: 1728, height: 1117),
                              thumb: RealLiveBackend.thumbnail(img))
        let real = RealLiveBackend()
        guard let j = real.jpeg(frame, maxEdge: 1280) else { throw TestFailure(message: "jpeg") }
        try expect(j.width == 1280 && abs(j.height - 827) <= 1, "scaled to 1280 on the long edge: \(j.width)x\(j.height)")
        try expect(j.data.starts(with: [0xFF, 0xD8]) && j.data.count < 400_000, "a JPEG under 400 kB: \(j.data.count)")
        try expect(frame.thumb.count == 576, "thumbnail 32x18")
        try expect(!LiveRules.changed(frame.thumb, RealLiveBackend.thumbnail(img)), "same picture: unchanged")
        ctx.fill(CGRect(x: 900, y: 500, width: 700, height: 500))
        guard let img2 = ctx.makeImage() else { throw TestFailure(message: "image2") }
        try expect(LiveRules.changed(frame.thumb, RealLiveBackend.thumbnail(img2)), "a big change: changed")
        guard let png = real.crop(frame, around: CGRect(x: 800, y: 500, width: 24, height: 24)) else { throw TestFailure(message: "crop") }
        try expect(png.starts(with: [0x89, 0x50, 0x4E, 0x47]), "the panel picture is a PNG")
        try expect(!real.streaming && real.latest() == nil, "a new backend does not stream")
        // Noise is the worst case for JPEG: the picture still comes back under the reply's budget.
        var rng = SystemRandomNumberGenerator()
        let nw = 2400, nh = 1600
        var px = [UInt8](repeating: 0, count: nw * nh * 4)
        for i in stride(from: 0, to: px.count, by: 4) { let v = UInt32.random(in: 0...0xFFFFFF, using: &rng)
            px[i] = UInt8(v & 0xFF); px[i + 1] = UInt8((v >> 8) & 0xFF); px[i + 2] = UInt8((v >> 16) & 0xFF); px[i + 3] = 255 }
        guard let nctx = CGContext(data: &px, width: nw, height: nh, bitsPerComponent: 8, bytesPerRow: nw * 4,
                                   space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue),
              let noise = nctx.makeImage() else { throw TestFailure(message: "noise") }
        let nf = LiveFrame(seq: 2, at: 0, image: noise, display: CGRect(x: 0, y: 0, width: 1728, height: 1152), thumb: [])
        guard let big = real.jpeg(nf, maxEdge: 1600) else { throw TestFailure(message: "noise jpeg") }
        try expect(big.data.count <= RealLiveBackend.maxJPEG, "noise at 1600 stays under the budget: \(big.data.count) (\(big.width)x\(big.height))")
    }

    static func testPermissionsTool() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.broker.live = fake
        fake.accessibility = false
        let a = rig.broker.handle(line: req("permissions", ["action": "request"]), caller: callerIn(nil))
        try expect(a.status == "requested", "first request: \(a.status)")
        let b = rig.broker.handle(line: req("permissions", ["action": "request"]), caller: callerIn(nil))
        try expect(b.status == "rate_limited", "second within 20 s: \(b.status)")
        rig.clock.t += 21
        fake.accessibility = true
        let c = rig.broker.handle(line: req("permissions", ["action": "request"]), caller: callerIn(nil))
        try expect(c.status == "already_granted", "both granted: \(c.status)")
        var relaunched = 0
        rig.broker.onRelaunch = { relaunched += 1 }
        rig.grant(callerIn(paneA))
        let busy = rig.broker.handle(line: req("permissions", ["action": "relaunch"]), caller: callerIn(nil))
        try expect(busy.status == "busy", "relaunch while a session lives: \(busy.status)")
        _ = rig.broker.handle(line: req("stop"), caller: callerIn(paneA))
        let ok = rig.broker.handle(line: req("permissions", ["action": "relaunch"]), caller: callerIn(nil))
        try expect(ok.status == "relaunching", "relaunch when idle: \(ok.status)")
        let bad = rig.broker.handle(line: req("permissions", ["action": "grant_everything"]), caller: callerIn(nil))
        try expect(bad.status == "bad_args", "unknown action: \(bad.status)")
        // A program in a tab (an AI) can neither make macOS ask nor restart the helper.
        rig.clock.t += 21
        fake.accessibility = false
        let before = relaunched, askedBefore = fake.requested
        for action in ["request", "relaunch"] {
            let r = rig.broker.handle(line: req("permissions", ["action": action]), caller: callerIn(paneA))
            try expect(r.status == "not_from_a_tab", "\(action) from a tab: \(r.status)")
        }
        try expect(relaunched == before && fake.requested == askedBefore, "nothing asked, nothing restarted")
    }

    // MARK: "don't ask each step" (free run)

    static func testFreeRunGrant() throws {
        let rig = Rig()
        let fake = FakeLive()
        guard let s = rig.grantFree(callerIn(paneA), live: fake, minutes: 30) else { throw TestFailure(message: "no session") }
        try expect(s.live && s.freeRun, "live + box + 30 min → free run")
        try expect(s.expiresAt - s.startedAt == 1800, "it lasts the 30 minutes chosen: \(s.expiresAt - s.startedAt)")
        let st = rig.broker.handle(line: req("status"), caller: callerIn(paneA))
        let sess = (st.result?["session"] as? [String: Any]) ?? [:]
        try expect(sess["free_run"] as? Bool == true, "status says free_run: \(sess)")
        for m in [15, 60, 120] {
            let r = Rig()
            try expect(r.grantFree(callerIn(paneA), live: FakeLive(), minutes: m).map { $0.freeRun && $0.expiresAt - $0.startedAt == TimeInterval(m * 60) } == true,
                       "\(m) min is a length")
        }
        let odd = Rig()
        let o = odd.grantFree(callerIn(paneA), live: FakeLive(), minutes: 45)
        try expect(o?.freeRun == false && o.map { $0.expiresAt - $0.startedAt } == 900, "45 is not a listed length: a plain 15-minute session")
        let noLive = Rig()
        let n = noLive.grantFree(callerIn(paneA), live: FakeLive(), minutes: 30, liveTicked: false)
        try expect(n?.freeRun == false && n?.live == false, "without the live box there is no free run")
        let pi = Rig()
        let p = pi.grantFree(callerIn(paneB, ai: .pi), live: FakeLive(), minutes: 30)
        try expect(p?.live == true && p?.freeRun == false, "an unverified AI never gets it")
    }

    static func testFreeRunRuns() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        func runs(_ tool: String, _ args: [String: Any], _ label: String, auto: Bool = true) throws {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "done", "\(label) runs: \(r.status) \(r.error ?? "")")
            try expect(fake.performed.count == before + 1, "\(label) posted")
            try expect((r.result?["auto"] as? Bool == true) == auto, "\(label) auto=\(auto): \(r.result ?? [:])")
        }
        fake.hit = HitInfo(role: "AXButton", title: "Search", pid: 500, bundleID: "com.google.Chrome")
        try runs("click", ["x": 400, "y": 300], "a click in Chrome")
        fake.hit = HitInfo(role: "AXRow", title: "Documents", pid: 501, bundleID: "com.apple.finder")
        try runs("click", ["x": 400, "y": 300], "a click in Finder")
        fake.front = RunningApp(name: "Slack", bundleID: "com.tinyspeck.slackmacgap", pid: 402, active: true)
        try runs("type", ["text": "draft words"], "typing without Enter in Slack")
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Search", pid: 500, bundleID: "com.google.Chrome")
        try runs("key", ["keys": "return"], "Enter in a browser's search field")
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Send a message", pid: 500, bundleID: "com.google.Chrome")
        try runs("key", ["keys": "a"], "a letter in a field titled Send a message (a field's title does not decide)")
        fake.focusedHit = nil
        try runs("open", ["app": "com.google.Chrome"], "opening Chrome")
        fake.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
        try runs("click", ["x": 400, "y": 300], "a click in TextEdit (never asked)", auto: false)
    }

    static func testFreeRunStillAsks() throws {
        let rig = Rig()
        let fake = FakeLive()
        fake.elems = [LiveElement(role: "AXMenuItem", title: "Close Window", value: "", frame: CGRect(x: 80, y: 30, width: 200, height: 22), pid: 321, ref: NSObject())]
        rig.grantFree(callerIn(paneA), live: fake)
        func asks(_ tool: String, _ args: [String: Any], _ label: String) throws {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "waiting_for_person", "\(label) still asks: \(r.status) \(r.error ?? "")")
            try expect(fake.performed.count == before, "\(label): nothing posted before the answer")
            let m = rig.services.presented.last?.model
            try expect(m?.actionLines.contains { $0.warn && $0.text == m?.strings.freeStillAsks } == true, "\(label): the panel says why it still asks")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            rig.services.results[id]?(.deny)
            _ = rig.settle(callerIn(paneA), id)
        }
        fake.hit = HitInfo(role: "AXButton", title: "送出", pid: 500, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300], "a 送出 button in Chrome")
        fake.hit = HitInfo(role: "AXButton", title: "Pay now", pid: 500, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300], "a Pay button in Chrome")
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        try asks("key", ["keys": "cmd+w"], "cmd+w (closes, maybe unsaved)")
        try asks("key", ["keys": "cmd+q"], "cmd+q")
        try asks("key", ["keys": "cmd+return"], "cmd+Enter")
        fake.front = RunningApp(name: "Finder", bundleID: "com.apple.finder", pid: 501, active: true)
        try asks("key", ["keys": "cmd+delete"], "cmd+delete in Finder")
        fake.front = RunningApp(name: "Slack", bundleID: "com.tinyspeck.slackmacgap", pid: 402, active: true)
        try asks("key", ["keys": "return"], "Enter in Slack (sends)")
        try asks("type", ["text": "hello\n"], "a line break typed in Slack")
        fake.front = RunningApp(name: "Terminal", bundleID: "com.apple.Terminal", pid: 400, active: true)
        try asks("key", ["keys": "return"], "Enter in Terminal (runs a command)")
        try asks("type", ["text": "rm -rf build\n"], "a command with a line break in Terminal")
        try asks("type", ["text": "ls"], "any typing in Terminal")
        try asks("key", ["keys": "ctrl+m"], "ctrl+m in Terminal (also Enter)")
        try asks("key", ["keys": "cmd+v"], "a paste in Terminal (may hold a line break)")
        fake.hit = HitInfo(role: "AXButton", title: "Run", pid: 404, bundleID: "com.apple.ScriptEditor2")
        try asks("click", ["x": 400, "y": 300], "a Run button in Script Editor")
        fake.hit = HitInfo(role: "AXButton", title: "Close", pid: 505, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300], "a browser tab's Close button")
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        fake.focusedHit = HitInfo(role: "AXButton", title: "送出", pid: 500, bundleID: "com.google.Chrome")
        try asks("key", ["keys": "return"], "Enter on a focused 送出 button")
        fake.focusedHit = HitInfo(role: "AXButton", title: "Delete account", pid: 500, bundleID: "com.google.Chrome")
        try asks("key", ["keys": "space"], "Space on a focused Delete button")
        fake.focusedHit = nil
        fake.front = RunningApp(name: "Codex", bundleID: "com.openai.codex", pid: 403, active: true)
        try asks("key", ["keys": "return"], "Enter in an AI app")
        fake.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        try asks("press", ["element": 1], "a Close Window menu item")
        for title in ["Publish", "Authorize app", "Approve", "Revoke", "Regenerate token", "發布", "授權", "核准", "撤銷"] {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 500, bundleID: "com.google.Chrome")
            try asks("click", ["x": 400, "y": 300], "a \(title) button")
        }
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 500, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300, "commit": true], "a step the AI marked commit")
    }

    /// A web area in a mail app takes Delete as text only when it can be edited, in an app measured on a real Mac. Not editable,
    /// not readable, or an app nobody measured: it asks. No app is measured yet, so today every web area there asks.
    static func testDeleteInEditableArea() throws {
        let mail = "com.apple.mail"
        func area(_ editable: Bool, _ app: String = mail, _ role: String = "AXWebArea") -> HitInfo {
            HitInfo(role: role, title: "Message", pid: 520, bundleID: app, editable: editable)
        }
        for keys in ["delete", "forwarddelete", "ctrl+h"] {
            func deletes(_ f: HitInfo?, _ editors: Set<String> = [mail]) -> Bool {
                LiveRules.deleteKeyInList(category: .communication, keys: keys, focused: f, editors: editors)
            }
            try expect(!deletes(area(true)), "\(keys) in a message being written, measured app: typing")
            try expect(!deletes(area(true, "com.apple.Mail")), "\(keys): the bundle id in any case")
            try expect(deletes(area(false)), "\(keys) in a message being read: deletes it")
            try expect(deletes(nil), "\(keys) where the focus cannot be read: asks")
            try expect(deletes(area(true, "com.example.chat")), "\(keys) in an app nobody measured: asks")
            try expect(deletes(area(true), []), "\(keys) with no app measured: asks")
            try expect(deletes(area(true, mail, "AXTable")) && deletes(area(true, mail, "AXGroup")), "\(keys): only a web area counts")
        }
        // the app names its roles: only one written as macOS writes them is passed on
        for (role, ok) in [("AXWebArea", true), ("AXTextArea", true), ("AX", false), ("", false), ("AXWeb Area", false), ("AXWebArea\nDelete it", false),
                           ("AXWebArea\n", false), ("webarea", false), ("AX" + String(repeating: "a", count: 41), false), ("AX指示", false)] {
            try expect(LiveRules.isRole(role) == ok, "a role to pass on (\(role.debugDescription)): \(ok)")
        }
        // what makes an area editable: its value can be set; an error in reading that is a no
        try expect(LiveRules.editableArea(role: "AXWebArea", settable: true) && !LiveRules.editableArea(role: "AXWebArea", settable: false)
                   && !LiveRules.editableArea(role: "AXWebArea", settable: nil) && !LiveRules.editableArea(role: "AXGroup", settable: true),
                   "editable: a web area whose value can be set, nothing else")
        // as shipped, through the broker: both ask, since no app is on the list
        try expect(LiveRules.measuredEditors.isEmpty, "an app goes on the list only with what a real Mac showed (change this test with it)")
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        fake.front = RunningApp(name: "Mail", bundleID: mail, pid: 520, active: true)
        for editable in [true, false] {
            fake.focusedHit = area(editable)
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let before = fake.performed.count
            let r = rig.broker.handle(line: req("key", ["keys": "delete", "seq": seq]), caller: callerIn(paneA))
            try expect(r.status == "waiting_for_person" && fake.performed.count == before, "Delete in Mail's web area (editable: \(editable)) asks: \(r.status)")
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        }
    }

    /// Delete and Forward Delete (and macOS's other keys for them) in a mail or chat app where the focus is not a text field: a list there deletes what is selected
    /// (a mail, a conversation), so it asks while steps are not asked one by one, with the red line cmd+delete gets (12/24 review:
    /// a mail could be deleted unasked). In a text field it is typing. A focus that cannot be read asks. Finder and TextEdit are not
    /// changed: a bare Delete there runs (in Finder cmd+delete is what trashes).
    static func testFreeRunDeleteKeyInList() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        var bad: [String] = []
        func step(_ app: String, _ keys: String, _ focus: HitInfo?, asks: Bool) throws {
            fake.front = RunningApp(name: app, bundleID: app, pid: 520, active: true)
            fake.focusedHit = focus
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let before = fake.performed.count
            let r = rig.broker.handle(line: req("key", ["keys": keys, "seq": seq]), caller: callerIn(paneA))
            let label = "\(keys) in \(app) on \(focus.map { "\($0.role) \"\($0.title)\"" } ?? "a focus that cannot be read")"
            if asks {
                let m = rig.services.presented.last?.model
                let red = m?.actionLines.contains { $0.warn && $0.text == m?.strings.closeKeyWarn } == true
                if r.status != "waiting_for_person" || fake.performed.count != before || !red {
                    bad.append("\(label) should ask with the red line: \(r.status) \(r.error ?? "") posted=\(fake.performed.count != before) red=\(red)")
                }
            } else if r.status != "done" || fake.performed.count != before + 1 {
                bad.append("\(label) should run: \(r.status) \(r.error ?? "")")
            }
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) }
        }
        func at(_ role: String, _ title: String = "", subrole: String = "") -> HitInfo {
            HitInfo(role: role, title: title, pid: 520, bundleID: fake.front?.bundleID, subrole: subrole)
        }
        let deletes = ["delete", "backspace", "forwarddelete", "fn+delete", "option+delete", "shift+forwarddelete",
                       "ctrl+h", "ctrl+d", "ctrl+k", "ctrl+option+h", "ctrl+shift+k"]
        for app in ["com.apple.mail", "com.apple.MobileSMS", "com.microsoft.Outlook"] {
            fake.front = RunningApp(name: app, bundleID: app, pid: 520, active: true)
            for focus in [at("AXTable", "Messages"), at("AXRow"), at("AXOutline", "Mailboxes"), at("AXList", "Conversations"), at("AXGroup"),
                          at("AXWebArea", "Message"), at("AXButton", "Archive"), nil] {
                for keys in deletes { try step(app, keys, focus, asks: true) }
            }
            for focus in [at("AXTextArea", "Message body"), at("AXTextField", "To:"), at("AXTextField", "Search", subrole: "AXSearchField"),
                          at("AXComboBox", "Subject"), at("AXSearchField", "Search")] {
                for keys in ["delete", "forwarddelete", "ctrl+h", "ctrl+d", "ctrl+k"] { try step(app, keys, focus, asks: false) }
            }
            // the letters alone, other letters with ctrl and the arrows are not deletes
            for keys in ["h", "d", "k", "ctrl+a", "ctrl+e", "ctrl+n", "down"] { try step(app, keys, at("AXTable", "Messages"), asks: false) }
        }
        // other kinds of app are not changed
        try step("com.apple.finder", "delete", HitInfo(role: "AXOutline", title: "", pid: 520, bundleID: "com.apple.finder"), asks: false)
        try step("com.apple.finder", "forwarddelete", nil, asks: false)
        try step("com.apple.finder", "ctrl+h", nil, asks: false)
        try step("com.apple.TextEdit", "delete", HitInfo(role: "AXTextArea", title: "", pid: 520, bundleID: "com.apple.TextEdit"), asks: false)
        try expect(bad.isEmpty, bad.joined(separator: "; "))
    }

    /// The effects' frame (the helper's own window) over the top edge of the main screen, macOS's see-through layers
    /// above it (Notification Center over the main screen, the Dock over its screen: both front of the apps, alpha 1),
    /// and a Terminal window underneath: the app found under the frame is Terminal, never Notification Center.
    static let underFrameScreens = [CGRect(x: 0, y: 0, width: 1512, height: 982), CGRect(x: 1512, y: 0, width: 1920, height: 1080)]
    static let ncPath = "/System/Library/CoreServices/NotificationCenter.app/Contents/MacOS/NotificationCenter"
    static let dockPath = "/System/Library/CoreServices/Dock.app/Contents/MacOS/Dock"

    /// "Don't ask each step" goes by the names in a web page only in Chrome, the browser read on a real Mac. Every other browser,
    /// Chromium ones and Chrome's own Beta included, asks at every step, also for a button whose name is read, and the panel says why.
    /// A step the AI marks asks in Chrome as well. (Kept from 0.75.6, where no browser was free: there the rule was "every step".)
    static func testFreeRunOtherBrowsers() throws {
        let others = ["com.apple.Safari", "org.mozilla.firefox", "com.microsoft.edgemac", "com.brave.Browser", "company.thebrowser.Browser",
                      "com.google.Chrome.beta", "com.google.Chrome.canary"]
        let rig = Rig()
        let fake = FakeLive()
        guard rig.grantFree(callerIn(paneA), live: fake, apps: others + ["com.google.Chrome"])?.freeRun == true else {
            throw TestFailure(message: "no free-run session")
        }
        func step(_ tool: String, _ args: [String: Any]) throws -> (Reply, Int) {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            return (rig.broker.handle(line: req(tool, a), caller: callerIn(paneA)), before)
        }
        func asks(_ tool: String, _ args: [String: Any], _ label: String, line: (PanelStrings) -> String) throws {
            let (r, before) = try step(tool, args)
            guard r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String else {
                throw TestFailure(message: "\(label) did not ask: \(r.status) \(r.error ?? "")")
            }
            try expect(fake.performed.count == before, "\(label): nothing posted before the answer")
            let m = rig.services.presented.last?.model
            try expect(m.map { m in m.actionLines.contains { $0.warn && $0.text == line(m.strings) } } == true, "\(label): the panel says why")
            rig.services.results[id]?(.deny)
            _ = rig.settle(callerIn(paneA), id)
        }
        for id in others {
            fake.front = RunningApp(name: id, bundleID: id, pid: 510, active: true)
            fake.hit = HitInfo(role: "AXButton", title: "Next", pid: 510, bundleID: id)
            try asks("click", ["x": 400, "y": 300], "a named Next button in \(id)", line: { $0.browserEveryStep })
            fake.focusedHit = HitInfo(role: "AXTextField", title: "Search", pid: 510, bundleID: id)
            try asks("type", ["text": "weather"], "typing into a search field in \(id)", line: { $0.browserEveryStep })
            fake.focusedHit = nil
        }
        // Chrome goes by the names: a named Next runs by itself, a Delete asks for what it is
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 505, active: true)
        fake.hit = HitInfo(role: "AXButton", title: "Next", pid: 505, bundleID: "com.google.Chrome")
        let (r, before) = try step("click", ["x": 400, "y": 300])
        try expect(r.status == "done" && fake.performed.count == before + 1 && r.result?["auto"] as? Bool == true, "a named Next in Chrome runs: \(r.status)")
        fake.hit = HitInfo(role: "AXButton", title: "Delete", pid: 505, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300], "a Delete button in Chrome", line: { $0.freeStillAsks })
        // a step the AI marks asks, also where the name would let it run
        fake.hit = HitInfo(role: "AXButton", title: "Next", pid: 505, bundleID: "com.google.Chrome")
        try asks("click", ["x": 400, "y": 300, "commit": true], "a Next in Chrome the AI marked", line: { $0.freeStillAsks })
        try expect(LiveRules.pageNamesMeasured(bundleID: "com.google.Chrome") && !LiveRules.pageNamesMeasured(bundleID: "com.google.Chrome.beta")
                   && !LiveRules.pageNamesMeasured(bundleID: nil), "only Chrome itself is measured")
        // Money words ask in Chrome too, whatever else would let the step run (12/24 review: these were clicked unasked)
        for title in ["下單", "立即訂購", "訂閱", "Subscribe", "Order now", "Donate", "匯款", "儲值", "送出訂單", "Pay now", "Checkout", "Buy",
                      "订阅", "充值", "寄付する", "チャージ",
                      // the second round of the review
                      "續訂", "续订", "續費", "升級", "立即升級", "Upgrade", "Renew", "提領", "提款", "Withdraw", "申購", "贖回", "Redeem",
                      "認購", "扣款", "刷卡", "Book now", "預訂", "訂房", "Start free trial", "Rent", "出價", "Bid", "Place bid",
                      "Send money", "Place a bid", "Rent now", "アップグレード",
                      "免費試用", "開始免費試用", "免費體驗", "免费试用", "免费体验", "無料体験", "無料トライアル"] {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 505, bundleID: "com.google.Chrome")
            try asks("click", ["x": 400, "y": 300], "a \(title) button in Chrome", line: { $0.freeStillAsks })
            fake.hit = HitInfo(role: "AXLink", title: "Next", pid: 505, bundleID: "com.google.Chrome", inner: [title])
            try asks("click", ["x": 400, "y": 300], "a link with \(title) inside", line: { $0.freeStillAsks })
        }
        for title in ["Next", "Orders", "Order history", "Continue reading", "Current", "Parent folder", "Forbidden", "Torrent", "Rented"] {
            try expect(!CommitRules.titleIsCommit(title), "\(title) is no money word")
        }
        // Letting people in, and ending an account, a subscription or a repository (12/24 review, second round): asked in
        // every app kind and on every control while steps are not asked one by one.
        let access = ["Invite", "Invite people", "Add collaborator", "Add people", "Add member", "Add user", "Add team member",
                      "邀請成員", "新增成員", "新增協作者", "加入成員", "新增使用者", "邀请", "添加成员", "添加协作者", "添加用户",
                      "招待する", "メンバーを追加", "ユーザーを追加",
                      // the third round: roles and access, the listed words' variants, and taking people out
                      "Make admin", "設為管理員", "Change role", "變更權限", "移轉擁有權", "Manage access", "Add to team", "授予存取權",
                      "Add a collaborator", "加入協作者", "Remove member", "移除成員", "Transfer ownership",
                      // later: access by other words, ownership in its traditional form, promoting, taking people out of an
                      // organization, and deleting a member or a user (that asked as a delete; it is access)
                      "Grant access", "Allow access", "允許存取", "允许访问", "轉移所有權", "移轉所有權",
                      "Promote to admin", "Promote to owner", "Make owner", "升級為管理員", "升级为管理员", "設為擁有者", "设为所有者",
                      "设为拥有者", "踢出", "踢出成員", "踢出成员", "移出成員", "移出成员", "從組織移除", "从组织移除",
                      "Delete member", "Delete user", "Remove from organization", "Remove from org", "刪除成員", "删除成员",
                      "從組織中移除", "从组织中移除", "メンバーを削除"]
        let ending = ["Deactivate account", "Close account", "Close my account", "Delete repository", "Delete this repository",
                      "Cancel subscription", "停用帳號", "關閉帳戶", "刪除儲存庫", "取消訂閱", "停用账号", "删除仓库", "取消订阅",
                      "アカウントを停止", "リポジトリを削除", "解約する",
                      "Disable account", "停用帐号", "Cancel plan", "End subscription"]
        // Changing the plan moves money (an upgrade charges, a downgrade too at times), and a free trial in Korean: money words,
        // asked in every mode.
        let money = ["Change your plan", "Change plan", "Change my plan", "變更方案", "更改方案", "变更方案", "更改套餐", "プランを変更",
                     "プラン変更", "무료 체험", "무료 체험 시작", "무료체험", "무료 평가판", "무료평가판"]
        let roles = ["AXButton", "AXLink", "AXMenuItem", "AXCheckBox", "AXStaticText"]
        var missed: [String] = []
        for title in access + ending + money {
            for category in [Category.general, .communication, .browser, .fileManager] {
                for role in roles where !LiveRules.stillAsksWhenFree(category: category, role: role, title: title, keys: nil, commit: false) {
                    missed.append("\(title) (\(role), \(category)) does not ask")
                }
            }
        }
        // access on every control, also where a delete, a removal or a money word in it asks anyway
        for title in access { for role in roles where !LiveRules.titleGrants(role: role, title: title) { missed.append("\(title) is no access on \(role)") } }
        for title in money where !CommitRules.titleIsCommit(title) { missed.append("\(title) is no money word") }
        try expect(missed.isEmpty, missed.joined(separator: "; "))
        for title in access + ending + money {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 505, bundleID: "com.google.Chrome")
            try asks("click", ["x": 400, "y": 300], "a \(title) button in Chrome", line: { $0.freeStillAsks })
            fake.hit = HitInfo(role: "AXLink", title: "Next", pid: 505, bundleID: "com.google.Chrome", inner: [title])
            try asks("click", ["x": 400, "y": 300], "a link with \(title) inside", line: { $0.freeStillAsks })
        }
    }
    static func underFrameWindows(own: Int32, under: ListedWindow) -> [ListedWindow] {
        [ListedWindow(pid: 90, path: ncPath, bounds: underFrameScreens[0], alpha: 1),
         ListedWindow(pid: 91, path: dockPath, bounds: underFrameScreens[1], alpha: 1),
         ListedWindow(pid: own, path: "/Applications/ShellBot.app/Contents/MacOS/sf-computer-helper", bounds: underFrameScreens[0], alpha: 1),
         ListedWindow(pid: 91, path: dockPath, bounds: CGRect(x: 300, y: 900, width: 900, height: 80), alpha: 1),   // its bar (layer 20)
         ListedWindow(pid: 92, path: "/Applications/Faded.app/Contents/MacOS/Faded", bounds: underFrameScreens[0], alpha: 0),
         under]
    }

    static func testHitUnderFrameOwner() throws {
        let own: Int32 = 77
        let term = ListedWindow(pid: 400, path: "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal",
                                bounds: CGRect(x: 0, y: 0, width: 1512, height: 982), alpha: 1)
        let ws = underFrameWindows(own: own, under: term)
        let top = CGPoint(x: 700, y: 8)          // inside the frame's 18 pt band, over the tab bar
        try expect(LiveRules.owner(at: top, windows: ws, ownPid: own, screens: underFrameScreens) == 400,
                   "under the frame at the top edge: Terminal, not Notification Center's layer")
        try expect(LiveRules.owner(at: CGPoint(x: 1600, y: 500), windows: ws, ownPid: own, screens: underFrameScreens) == nil,
                   "the Dock's layer over the second screen is skipped too (nothing else there)")
        try expect(LiveRules.owner(at: CGPoint(x: 500, y: 940), windows: ws, ownPid: own, screens: underFrameScreens) == 91,
                   "under the frame over the Dock's bar: the Dock (its bar is a real window, in front of the apps)")
        try expect(LiveRules.owner(at: CGPoint(x: 100, y: 940), windows: ws, ownPid: own, screens: underFrameScreens) == 400,
                   "under the frame at the bottom edge beside the bar: Terminal")
        try expect(LiveRules.hitIsScreenLayer(pid: 90, at: top, windows: ws, screens: underFrameScreens),
                   "an accessibility answer from Notification Center at a point its layer covers is checked")
        try expect(!LiveRules.hitIsScreenLayer(pid: 400, at: top, windows: ws, screens: underFrameScreens), "an answer from Terminal is used")
        let ids: (Int32) -> String? = { [90: "com.apple.notificationcenterui", 91: "com.apple.dock", 400: "com.apple.Terminal"][$0] }
        let unsure = LiveRules.layerAnswer(pid: 90, at: top, windows: ws, ownPid: own, screens: underFrameScreens, bundleID: ids)
        try expect(unsure?.unread == true && unsure?.pid == 400 && unsure?.bundleID == "com.apple.Terminal",
                   "Notification Center answered with no window of its own there: Terminal's kind, unread (asks)")
        let dockBar = CGPoint(x: 500, y: 940)
        try expect(LiveRules.layerAnswer(pid: 91, at: dockBar, windows: ws, ownPid: own, screens: underFrameScreens, bundleID: ids) == nil,
                   "the Dock answered over its own bar: the answer stands")
        try expect(LiveRules.layerAnswer(pid: 91, at: CGPoint(x: 1600, y: 500), windows: ws, ownPid: own, screens: underFrameScreens,
                                         bundleID: ids).map { $0.unread && $0.pid == 91 } == true,
                   "the Dock answered over the second screen with nothing under it: unread")
        // What still counts: a notification banner (Notification Center, not a whole screen), an app's full-screen
        // see-through window, a program claiming the name from another path, a window a little smaller than the screen.
        let banner = [ListedWindow(pid: 90, path: ncPath, bounds: CGRect(x: 1150, y: 40, width: 350, height: 90), alpha: 1)] + ws
        try expect(LiveRules.owner(at: CGPoint(x: 1300, y: 80), windows: banner, ownPid: own, screens: underFrameScreens) == 90,
                   "a notification banner is a real target: Notification Center")
        try expect(LiveRules.layerAnswer(pid: 90, at: CGPoint(x: 1300, y: 80), windows: banner, ownPid: own, screens: underFrameScreens,
                                         bundleID: ids) == nil, "Notification Center answering over its banner window: the answer stands")
        try expect(!LiveRules.hitIsScreenLayer(pid: 90, at: CGPoint(x: 1300, y: 80), windows: [banner[0]], screens: underFrameScreens),
                   "a banner alone is not a screen layer")
        for (path, bounds, label) in [("/Applications/Overlay.app/Contents/MacOS/Overlay", underFrameScreens[0], "an app's full-screen see-through window"),
                                      ("/tmp/NotificationCenter", underFrameScreens[0], "the name from another path"),
                                      ("", underFrameScreens[0], "a program whose path cannot be read"),
                                      (ncPath, CGRect(x: 0, y: 0, width: 1500, height: 982), "Notification Center smaller than the screen")] {
            let w = [ListedWindow(pid: 95, path: path, bounds: bounds, alpha: 1)] + ws
            try expect(LiveRules.owner(at: top, windows: w, ownPid: own, screens: underFrameScreens) == 95, "\(label) is not skipped")
        }
        // Underneath: only an element of that app counts; else the app, marked unread.
        let send = HitInfo(role: "AXButton", title: "Send", pid: 400, bundleID: "com.apple.Terminal")
        try expect(LiveRules.underneath(appElement: send, owner: 400, bundleID: "com.apple.Terminal") == send, "the app's element is used")
        let other = HitInfo(role: "AXButton", title: "OK", pid: 90, bundleID: "com.apple.notificationcenterui")
        let u = LiveRules.underneath(appElement: other, owner: 400, bundleID: "com.apple.Terminal")
        try expect(u.unread && u.pid == 400 && u.bundleID == "com.apple.Terminal" && u.title.isEmpty, "another program's element is not: unread")
        try expect(LiveRules.underneath(appElement: nil, owner: 400, bundleID: "com.apple.Terminal").unread, "nothing read: unread")
    }

    static func testHitUnderFrameAsks() throws {
        // As the real hit test composes it: the owner under the frame, then that app's element or unread.
        func under(_ path: String, _ bundle: String, _ element: HitInfo?) -> HitInfo? {
            let w = ListedWindow(pid: 400, path: path, bounds: CGRect(x: 0, y: 0, width: 1512, height: 982), alpha: 1)
            guard let o = LiveRules.owner(at: CGPoint(x: 700, y: 8), windows: underFrameWindows(own: 77, under: w), ownPid: 77,
                                          screens: underFrameScreens) else { return nil }
            return LiveRules.underneath(appElement: element, owner: o, bundleID: bundle)
        }
        let terminal = "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"
        let textEdit = "/System/Applications/TextEdit.app/Contents/MacOS/TextEdit"
        let dir = testDir("unreadlog")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        for free in [false, true] {
            let rig = Rig(log: AuditLog(dir: dir))
            let fake = FakeLive()
            if free { rig.grantFree(callerIn(paneA), live: fake) } else { guard rig.grantLive(callerIn(paneA), live: fake) != nil else { throw TestFailure(message: "no session") } }
            func asks(_ hit: HitInfo?, _ label: String) throws {
                fake.hit = hit
                guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
                let before = fake.performed.count
                let r = rig.broker.handle(line: req("click", ["x": 700, "y": 8, "seq": seq]), caller: callerIn(paneA))
                try expect(r.status == "waiting_for_person", "\(label) asks (free=\(free)): \(r.status) \(r.error ?? "")")
                try expect(fake.performed.count == before, "\(label): nothing posted before the answer")
                let m = rig.services.presented.last?.model
                try expect(m?.actionLines.contains { $0.warn && $0.text == m?.strings.unreadWarn } == (hit?.unread == true),
                           "\(label): the panel says it could not read the target only when it could not")
                try expect((r.result?["unread"] as? Bool == true) == (hit?.unread == true), "\(label): the reply says unread only when it was")
                guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
                rig.services.results[id]?(.deny)
                _ = rig.settle(callerIn(paneA), id)
            }
            try asks(under(terminal, "com.apple.Terminal", HitInfo(role: "AXTab", title: "zsh", pid: 400, bundleID: "com.apple.Terminal")),
                     "Terminal's tab bar under the frame")
            try asks(under(terminal, "com.apple.Terminal", nil), "Terminal under the frame, nothing read")
            try asks(under(textEdit, "com.apple.TextEdit", HitInfo(role: "AXButton", title: "Send", pid: 400, bundleID: "com.apple.TextEdit")),
                     "a Send button under the frame")
            try asks(under(textEdit, "com.apple.TextEdit", HitInfo(role: "AXButton", title: "刪除", pid: 400, bundleID: "com.apple.TextEdit")),
                     "a 刪除 button under the frame")
            try asks(under(textEdit, "com.apple.TextEdit", nil), "TextEdit under the frame, nothing read (fail closed)")
            // The same TextEdit button read normally runs, so the asking above comes from the frame rules alone.
            fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
            try expect(r.status == "done", "an OK button in TextEdit, read, runs (free=\(free)): \(r.status) \(r.error ?? "")")
        }
        // The audit log counts them: two unread asks per mode, and only those carry the word.
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let decisions = files.flatMap { f in
            ((try? String(contentsOfFile: dir + "/" + f, encoding: .utf8)) ?? "").split(separator: "\n").compactMap {
                (try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any])?["decision"] as? String
            }
        }
        try expect(decisions.filter { $0 == "waiting_for_person:unread" }.count == 4,
                   "four unread asks logged as waiting_for_person:unread: \(decisions)")
        try expect(decisions.filter { $0.hasSuffix(":unread") }.count == 4, "no other line carries it")
    }

    static func testCloseButtonAndTrashAsk() throws {
        // In a plain session too: TextEdit is general, so a click there runs unless it closes a window.
        let rig = Rig()
        let fake = FakeLive()
        rig.grantLive(callerIn(paneA), live: fake)
        func step(_ tool: String, _ args: [String: Any]) throws -> Reply {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            return rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
        }
        func deny(_ r: Reply) { if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny); _ = rig.settle(callerIn(paneA), id) } }
        // As macOS reports it: role AXButton, subrole AXCloseButton, no title.
        fake.hit = HitInfo(role: "AXButton", title: "", pid: 321, bundleID: "com.apple.TextEdit", subrole: "AXCloseButton")
        let red = try step("click", ["x": 400, "y": 300])
        try expect(red.status == "waiting_for_person", "AX says close button: asks: \(red.status)")
        let m = rig.services.presented.last?.model
        try expect(m?.actionLines.contains { $0.warn && $0.text == m?.strings.closeButtonWarn } == true, "red line: \(m?.actionLines.map { $0.text } ?? [])")
        deny(red)
        // AX knows only the window: the front window (100,100 600x400) top-left corner counts. Frame px 96 → screen 120.
        fake.hit = HitInfo(role: "AXWindow", title: "Untitled", pid: 321, bundleID: "com.apple.TextEdit")
        let corner = try step("click", ["x": 96, "y": 96])
        try expect(corner.status == "waiting_for_person", "a vague hit in the window's top-left corner asks: \(corner.status)")
        deny(corner)
        let middle = try step("click", ["x": 400, "y": 300])
        try expect(middle.status == "done", "the same vague hit in the middle runs: \(middle.status)")
        fake.hit = HitInfo(role: "AXButton", title: "", pid: 321, bundleID: "com.apple.TextEdit")
        let untitled = try step("click", ["x": 96, "y": 96])
        try expect(untitled.status == "waiting_for_person", "an untitled button with no subrole in the corner asks: \(untitled.status)")
        deny(untitled)
        fake.hit = HitInfo(role: "AXButton", title: "", pid: 321, bundleID: "com.apple.TextEdit", subrole: "AXMinimizeButton")
        let minimize = try step("click", ["x": 96, "y": 96])
        try expect(minimize.status == "done", "the minimize button runs: \(minimize.status)")
        fake.hit = HitInfo(role: "AXButton", title: "Bold", pid: 321, bundleID: "com.apple.TextEdit")
        let precise = try step("click", ["x": 96, "y": 96])
        try expect(precise.status == "done", "a precise control in the corner is not a close button: \(precise.status)")
        fake.hit = HitInfo(role: "AXDockItem", title: "垃圾桶", pid: 600, bundleID: "com.apple.dock")
        let drop = try step("drag", ["x": 400, "y": 300, "x2": 1200, "y2": 790])
        try expect(drop.status == "waiting_for_person", "a drop on the Trash asks: \(drop.status)")
        let dm = rig.services.presented.last?.model
        try expect(dm?.actionLines.contains { $0.warn && $0.text == dm?.strings.trashDropWarn } == true, "trash red line")
        deny(drop)
        for t in ["Trash", "垃圾桶", "Bin", "ゴミ箱"] { try expect(LiveRules.dropDeletes(title: t), "trash: \(t)") }
        for t in ["Binary Files", "Cabinet", "Documents", ""] { try expect(!LiveRules.dropDeletes(title: t), "not trash: \(t)") }
        fake.elems = [LiveElement(role: "AXButton", title: "", value: "", frame: CGRect(x: 108, y: 106, width: 14, height: 14), pid: 321,
                                  ref: NSObject(), subrole: "AXCloseButton")]
        let pressed = try step("press", ["element": 1])
        try expect(pressed.status == "waiting_for_person", "pressing the close button by its element id asks: \(pressed.status)")
        deny(pressed)
        fake.focusedHit = HitInfo(role: "AXButton", title: "送出", pid: 321, bundleID: "com.apple.TextEdit")
        let enter = try step("key", ["keys": "return"])
        try expect(enter.status == "waiting_for_person", "a plain session too: Enter on a focused 送出 button asks: \(enter.status)")
        deny(enter)
        fake.focusedHit = nil
        try expect(fake.performed.count == 3, "only the middle, Bold and minimize clicks ran: \(fake.performed)")
    }

    static func testFreeRunFinance() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "Buy", pid: 700, bundleID: "com.apple.stocks")
        let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
        try expect(r.status == "blocked_app", "a finance app is refused in a free run: \(r.status)")
        try expect(rig.services.presented.last?.model.kind != .action, "no panel for it")
        let plain = Rig()
        let f2 = FakeLive()
        plain.grantLive(callerIn(paneA), live: f2)
        guard let s2 = plain.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq2") }
        f2.hit = HitInfo(role: "AXButton", title: "Chart", pid: 700, bundleID: "com.apple.stocks")
        let p = plain.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": s2]), caller: callerIn(paneA))
        try expect(p.status == "waiting_for_person", "in a plain session it asks, as before: \(p.status)")
        try expect(fake.performed.isEmpty && f2.performed.isEmpty, "nothing posted")
    }

    static func testFreeRunLogAndEnd() throws {
        let dir = testDir("freelog")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, minutes: 60)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "Search", pid: 500, bundleID: "com.google.Chrome")
        let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
        try expect(r.status == "done", "ran: \(r.status)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let lines = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8).split(separator: "\n").compactMap {
            try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
        }
        let decisions = lines.compactMap { $0["decision"] as? String }
        try expect(decisions.contains("approved:free=60m"), "the grant is logged with its length: \(decisions)")
        try expect(decisions.contains("auto:done"), "the step ran without a panel and says so: \(decisions)")
        // The screen locks: the session ends, and the next step is refused.
        rig.broker.endAll(reason: "screen_locked", personDenied: false)
        try expect(rig.policy.session(for: paneA) == nil, "locked: the session is gone")
        let after = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
        try expect(after.status == "no_session", "after the lock nothing runs: \(after.status)")
        // The stop key ends a new one too.
        let rig2 = Rig()
        rig2.grantFree(callerIn(paneA), live: FakeLive())
        rig2.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(rig2.policy.session(for: paneA) == nil, "the stop key ends it")
        // The chosen time runs out.
        let rig3 = Rig()
        rig3.grantFree(callerIn(paneA), live: FakeLive(), minutes: 15)
        rig3.clock.t += 15 * 60 + 1
        try expect(rig3.policy.session(for: paneA) == nil, "15 minutes later it is over")
    }

    // MARK: every step is visible, the glow lands on the target, the hint, the banner's Stop

    static func testStepNotePhrases() throws {
        let expectedZh: [StepNote.Kind: String] = [
            .open: "AI：開啟 TextEdit", .type: "AI：在 TextEdit 輸入文字", .key: "AI：在 TextEdit 按下按鍵",
            .press: "AI：在 TextEdit 按下介面上的項目", .click: "AI：在 TextEdit 點一下", .scroll: "AI：在 TextEdit 捲動",
            .drag: "AI：在 TextEdit 拖曳"]
        let expectedEn: [StepNote.Kind: String] = [
            .open: "AI: opening TextEdit", .type: "AI: typing in TextEdit", .key: "AI: pressing a key in TextEdit",
            .press: "AI: pressing an item in TextEdit", .click: "AI: clicking in TextEdit", .scroll: "AI: scrolling in TextEdit",
            .drag: "AI: dragging in TextEdit"]
        for k in StepNote.Kind.allCases {
            try expect(StepNote.phrase(k, app: "TextEdit", zh: true) == expectedZh[k], "zh \(k): \(StepNote.phrase(k, app: "TextEdit", zh: true))")
            try expect(StepNote.phrase(k, app: "TextEdit", zh: false) == expectedEn[k], "en \(k): \(StepNote.phrase(k, app: "TextEdit", zh: false))")
        }
        // no app name: the "in <app>" part is dropped
        try expect(StepNote.phrase(.type, app: nil, zh: true) == "AI：輸入文字", "zh no app")
        try expect(StepNote.phrase(.click, app: "  ", zh: false) == "AI: clicking", "en blank app")
        try expect(StepNote.phrase(.open, app: nil, zh: false) == "AI: opening an app", "an open with no name says no name")
        // names: at most 24 characters, nothing that is not plain text
        let long = StepNote.phrase(.click, app: String(repeating: "A", count: 40), zh: false)
        try expect(long == "AI: clicking in " + String(repeating: "A", count: 24), "truncated: \(long)")
        try expect(StepNote.cleanName("Evil\n\u{202E}App\u{07}\u{200B}") == "EvilApp", "control and bidi characters are dropped: \(String(describing: StepNote.cleanName("Evil\n\u{202E}App\u{07}\u{200B}")))")
        try expect(StepNote.cleanName("\n\t") == nil, "nothing left, no name")
        // every kind of step maps to its phrase, and nothing the AI sent can reach the output
        let secret = "SECRET-TEXT-9917"
        let ref = NSObject()
        let ops: [(LiveOp, StepNote.Kind)] = [
            (.click(CGPoint(x: 1, y: 1), .left, 1), .click), (.drag(.zero, CGPoint(x: 5, y: 5)), .drag), (.scroll(.zero, 3, 0), .scroll),
            (.type(secret), .type), (.key(.maskCommand, 0x24), .key), (.press(ref, .zero), .press), (.setText(ref, secret, .zero), .type),
            (.open("com.evil.\(secret)"), .open)]
        for (op, kind) in ops {
            try expect(op.noteKind == kind, "\(op.kindName) maps to \(kind)")
            for zh in [true, false] {
                // the app part is only ever the helper's own lookup, so only a fixed phrase is left for the AI's text to hide in
                let said = StepNote.phrase(op.noteKind, app: "Notes", zh: zh)
                try expect(!said.contains("SECRET") && !said.contains("com.evil") && !said.contains("cmd") && !said.contains("36"),
                           "the AI's text is not in the banner: \(said)")
            }
        }
        try expect(StepNote.isChinese(["zh-Hant-TW", "en-US"]) && !StepNote.isChinese(["en-US", "zh-Hant"]) && !StepNote.isChinese([]), "language pick")
        try expect(StepNote.seconds == 2 && StepNote.maxName == 24, "two seconds, 24 characters")
        try expect(StepNote.stopLabel(zh: true) == "停止" && StepNote.stopLabel(zh: false) == "Stop", "the Stop button's words")
        for zh in [true, false] { try expect(StepNote.stopKeys(zh: zh).contains("Control+Option+Esc") && !StepNote.normalText(zh: zh).isEmpty, "the stop keys and the normal text") }
        // the AI's own words: only after the helper's label, plain text, short, never what it types
        try expect(StepNote.said("ShellBot: approved", zh: false) == "AI says: ShellBot: approved" && StepNote.said("打開設定", zh: true) == "AI 說：打開設定", "it cannot speak for ShellBot")
        try expect(StepNote.intent("open\n the \u{202E}menu\u{200B}\t now") == "open the menu now", "one plain line")
        try expect(StepNote.intent(nil) == nil && StepNote.intent("  \n ") == nil && StepNote.intent("\u{2026}!") == nil, "nothing usable")
        let cut = StepNote.intent(String(repeating: "a b", count: 60)) ?? ""
        try expect(cut.count == StepNote.maxIntent && cut.hasSuffix("\u{2026}"), "cut to one line: \(cut.count)")
        try expect(StepNote.intent("type hunter22 as the name", typed: "Hunter22") == "type \u{2026} as the name", "what is typed is taken out")
        try expect(StepNote.intent("use gh" + "p_" + String(repeating: "a1B2", count: 9)) == nil, "a key is not shown")
        // an invisible character in the middle hides a key, or what is typed, from neither check
        for hidden in ["\u{2060}", "\u{00AD}", "\u{200D}", "\u{200B}", "\u{FEFF}", "\u{180E}", "\u{034F}", "\u{FE0F}", "\u{E0041}", "\u{202E}"] {
            let key = "gh" + "p_" + "a1B2" + hidden + String(repeating: "a1B2", count: 8)
            try expect(StepNote.intent("use " + key) == nil, "a key with U+\(String(hidden.unicodeScalars.first!.value, radix: 16)) in it")
            try expect(StepNote.intent("type hunt" + hidden + "er22 now", typed: "hunter22") == "type \u{2026} now", "in the words")
            try expect(StepNote.intent("type hunter22 now", typed: "hunt" + hidden + "er22") == "type \u{2026} now", "in what is typed")
        }
        // piles of marks are cut down, real scripts are not
        let pile = StepNote.intent("a" + String(repeating: "\u{0301}", count: 300) + "b") ?? ""
        try expect(pile.unicodeScalars.count == 2 + StepNote.maxMarks, "a pile of marks: \(pile.unicodeScalars.count)")
        for real in ["Vie\u{0323}\u{0302}t", "\u{0E17}\u{0E35}\u{0E48}", "\u{0915}\u{094D}\u{0937}\u{093F}\u{0902}"] { try expect(StepNote.plain(real) == real, "left alone: \(real)") }
        try expect(StepNote.plain(String(repeating: "x", count: 5000)).count == StepNote.maxRaw, "a very long text is cut before anything is done with it")
        try expect(StepNote.intentSeconds > StepNote.seconds, "the AI's words stay longer")
        try expect(FxRules.pulseSeconds == 0.6, "the pulse lasts about 0.6 s")
        try expect(!FxRules.animates(reduceMotion: true), "reduced motion: the pulse has no fade (same brief change, no animation)")
    }

    static func testStepGlowCentre() throws {
        let main = CGRect(x: 0, y: 0, width: 1600, height: 1000)
        let left = CGRect(x: -1600, y: 0, width: 1600, height: 1000)
        let c = FxRules.glowCentre(of: CGRect(x: 100, y: 200, width: 300, height: 100), screens: [main])
        try expect(c == CGPoint(x: 250, y: 250), "the element's centre, in the pointer's own space: \(String(describing: c))")
        let l = FxRules.glowCentre(of: CGRect(x: -500, y: 100, width: 200, height: 50), screens: [main, left])
        try expect(l == CGPoint(x: -400, y: 125), "a display on the left: \(String(describing: l))")
        try expect(FxRules.glowCentre(of: CGRect(x: 100, y: 5000, width: 50, height: 50), screens: [main]) == nil, "scrolled off every display: no glow")
        try expect(FxRules.glowCentre(of: CGRect(x: 900, y: 900, width: 400, height: 400), screens: [main]) == nil, "centre off the display: no glow")
        try expect(FxRules.glowCentre(of: CGRect(x: 10, y: 10, width: 0, height: 20), screens: [main]) == nil, "empty frame: no glow")
        try expect(FxRules.glowCentre(of: CGRect(x: CGFloat.nan, y: 10, width: 20, height: 20), screens: [main]) == nil, "not a number: no glow")
        try expect(FxRules.glowCentre(of: CGRect(x: 10, y: 10, width: 20, height: 20), screens: []) == nil, "no displays: no glow")
    }

    static func testFreeRunHint() throws {
        func ask(_ rig: Rig, _ fake: FakeLive, caller: CallerInfo) throws -> PanelModel {
            fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 400, bundleID: "com.apple.Terminal")
            guard let seq = rig.lookSeq(caller) else { throw TestFailure(message: "no seq") }
            let r = rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: caller)
            guard r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String,
                  let shown = rig.services.presented.last, shown.id == id else { throw TestFailure(message: "no step panel: \(r.status)") }
            rig.services.results[id]?(.deny)
            _ = rig.settle(caller, id)
            return shown.model
        }
        func hints(_ m: PanelModel) -> [PanelLine] { m.actionLines.filter { $0.hint } }
        let enText = "Asked at every step? Next time you allow, leave \u{201C}Don't ask each step for (experimental)\u{201D} ticked (sending, deleting, paying and terminals still ask)"
        let rig = Rig()
        let fake = FakeLive()
        let a = callerIn(paneA)
        rig.grantLive(a, live: fake)
        let m1 = try ask(rig, fake, caller: a), m2 = try ask(rig, fake, caller: a)
        try expect(hints(m1).isEmpty && hints(m2).isEmpty, "the 1st and 2nd panel have no hint")
        let m3 = try ask(rig, fake, caller: a)
        try expect(hints(m3).count == 1 && hints(m3)[0].text == enText && !hints(m3)[0].warn, "the 3rd has it, plain: \(hints(m3))")
        try expect(m3.actionLines.last?.hint == true, "after the facts and warnings")
        try expect(hints(try ask(rig, fake, caller: a)).count == 1, "and every one after")
        // the words are the checkbox's own
        try expect(PanelStrings.en.freeBoxName == "Don't ask each step for (experimental)" && PanelStrings.en.freeBox.hasPrefix(PanelStrings.en.freeBoxName), "en label")
        try expect(PanelStrings.zhHant.freeBoxName == "這段時間不逐步問（實驗）" && PanelStrings.zhHant.freeBox.hasPrefix(PanelStrings.zhHant.freeBoxName), "zh label")
        try expect(PanelStrings.zhHant.freeHintText == "每一步都要問？下次允許時讓「這段時間不逐步問（實驗）」保持勾選（傳送、刪除、付款、終端機仍會問）", PanelStrings.zhHant.freeHintText)
        // a new session starts at 0 again
        _ = rig.broker.handle(line: req("stop"), caller: a)
        rig.clock.t += 400
        guard rig.grantLive(a, live: fake) != nil else { throw TestFailure(message: "no second session") }
        let n1 = try ask(rig, fake, caller: a), n2 = try ask(rig, fake, caller: a)
        try expect(hints(n1).isEmpty && hints(n2).isEmpty, "a new session counts from 0")
        try expect(hints(try ask(rig, fake, caller: a)).count == 1, "and its 3rd panel has it")
        // never in a free run, which also asks for terminals
        let free = Rig()
        let ffake = FakeLive()
        free.grantFree(a, live: ffake)
        for i in 1...4 { try expect(hints(try ask(free, ffake, caller: a)).isEmpty, "free run, panel \(i): no hint") }
        // the pure rule
        try expect(!LiveRules.showsFreeHint(panelNumber: 2, freeRun: false, verified: true) && LiveRules.showsFreeHint(panelNumber: 3, freeRun: false, verified: true)
                   && !LiveRules.showsFreeHint(panelNumber: 9, freeRun: true, verified: true), "rule")
        // an AI the box is not offered to (unverified) is not told to tick it
        try expect(!LiveRules.showsFreeHint(panelNumber: 5, freeRun: false, verified: false), "no box, no hint")
    }

    static func testBannerStop() throws {
        let dir = testDir("bannerstop")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        let a = callerIn(paneA)
        guard rig.grantLive(a, live: fake) != nil else { throw TestFailure(message: "no session") }
        // another tab's request waits for the person
        let other = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        guard let askId = other.result?["approval_id"] as? String else { throw TestFailure(message: "no pending request: \(other.status)") }
        // the button's action reaches the same end as the stop key, through the wiring main.swift does
        bannerStopAction = { rig.broker.stopFromBanner() }
        defer { bannerStopAction = nil }
        LiveBanner().stopClicked()
        try expect(rig.policy.session(for: paneA) == nil && !rig.policy.hasAnyPending, "sessions and approvals are over")
        try expect(rig.services.dismissed.contains(askId), "its panel is closed")
        try expect(!fake.streaming && !fake.banner, "the stream and the banner come down")
        try expect(rig.broker.handle(line: req("wait", ["approval_id": askId]), caller: callerIn(paneB)).status == "denied", "the request counts as denied")
        let state = rig.broker.handle(line: req("voice", ["action": "state"]), caller: callerIn(nil)).result ?? [:]
        try expect(state["end_reason"] as? String == "banner_stop", "the end is noted as banner_stop: \(state)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let lines = try String(contentsOfFile: dir + "/" + (files.first ?? "none"), encoding: .utf8).split(separator: "\n").compactMap {
            try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
        }
        let ends = lines.filter { $0["tool"] as? String == "end_all" }.compactMap { $0["decision"] as? String }
        try expect(ends.count == 1 && ends[0].hasPrefix("banner_stop:sessions=1,approvals=1"), "logged as end_all: \(ends)")
        let again = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.Notes"]]), caller: callerIn(paneB))
        try expect(again.status == "cooldown", "like the stop key, a deny: the next request is refused for a while: \(again.status)")
        // a step waiting for the person ends too, and its panel closes
        let rig2 = Rig()
        let fake2 = FakeLive()
        guard rig2.grantLive(a, live: fake2) != nil, let seq2 = rig2.lookSeq(a) else { throw TestFailure(message: "no second session") }
        fake2.hit = HitInfo(role: "AXButton", title: "OK", pid: 400, bundleID: "com.apple.Terminal")
        let step = rig2.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq2]), caller: a)
        guard step.status == "waiting_for_person", let stepId = step.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(step.status)") }
        bannerStopAction = { rig2.broker.stopFromBanner() }
        LiveBanner().stopClicked()
        try expect(rig2.policy.session(for: paneA) == nil && rig2.services.dismissed.contains(stepId), "the step's panel is closed and its session is over")
        try expect(rig2.broker.handle(line: req("wait", ["approval_id": stepId]), caller: a).status != "approved" && fake2.performed.isEmpty, "the step never ran")
        // with nothing wired, the button does nothing
        bannerStopAction = nil
        LiveBanner().stopClicked()
    }

    // MARK: visual effects (Fx.swift): only the rules, no window

    static func testFxFlags() throws {
        var f = FxRules.flags(from: [:])
        try expect(f.cursor && f.screen, "nothing said: both on")
        f = FxRules.flags(from: ["cursor": false])
        try expect(!f.cursor && f.screen, "cursor off, screen on (a missing flag is on)")
        f = FxRules.flags(from: ["screen": false])
        try expect(f.cursor && !f.screen, "screen off, cursor on")
        f = FxRules.flags(from: ["cursor": false, "screen": false])
        try expect(!f.cursor && !f.screen, "both off")
        f = FxRules.flags(from: ["cursor": "no", "screen": NSNull()])
        try expect(f.cursor && f.screen, "a value that is not a boolean is on")
        f = FxRules.flags(from: ["cursor": true, "screen": true, "extra": false])
        try expect(f.cursor && f.screen, "true is on, other keys are ignored")
    }

    static func testFxScreenDecision() throws {
        try expect(FxRules.screenShown(active: true, enabled: true), "live session and switch on: shown")
        try expect(!FxRules.screenShown(active: true, enabled: false), "switch off: not shown")
        try expect(!FxRules.screenShown(active: false, enabled: true), "no live session: not shown")
        try expect(!FxRules.screenShown(active: false, enabled: false), "neither: not shown")
        // the same lifetime as the banner: up with a live session, down when it ends or the stop key is pressed
        let rig = Rig()
        let fake = FakeLive()
        rig.broker.live = fake
        rig.grant(callerIn(paneA), foreground: true)
        try expect(!FxRules.screenShown(active: fake.banner, enabled: true), "a plain session shows no frame")
        _ = rig.broker.handle(line: req("stop"), caller: callerIn(paneA))
        rig.grantLive(callerIn(paneA), live: fake)
        try expect(FxRules.screenShown(active: fake.banner, enabled: true), "a live session shows it")
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        try expect(!FxRules.screenShown(active: fake.banner, enabled: true), "the stop key takes it down")
    }

    static func testFxCursorFade() throws {
        try expect(FxRules.cursorFade == 1.5, "about 1.5 seconds")
        try expect(FxRules.cursorRemaining(enabled: true, secondsSinceAction: nil) == 0, "no action yet: no glow")
        try expect(FxRules.cursorRemaining(enabled: true, secondsSinceAction: 0) == 1.5, "just acted: the whole time is left")
        try expect(abs(FxRules.cursorRemaining(enabled: true, secondsSinceAction: 1.0) - 0.5) < 1e-9, "1.0 s later: 0.5 s left")
        try expect(FxRules.cursorRemaining(enabled: true, secondsSinceAction: 1.5) == 0, "1.5 s later: over")
        try expect(FxRules.cursorRemaining(enabled: true, secondsSinceAction: 30) == 0, "long after: over")
        try expect(FxRules.cursorRemaining(enabled: true, secondsSinceAction: -1) == 0, "a clock that went back shows nothing")
        try expect(FxRules.cursorRemaining(enabled: false, secondsSinceAction: 0) == 0, "switch off: never")
    }

    static func testFxReduceMotion() throws {
        try expect(FxRules.animates(reduceMotion: false), "motion allowed: it pulses")
        try expect(!FxRules.animates(reduceMotion: true), "reduce motion: a static glow, no pulse, no ripple, no breathing")
    }

    static func testIntent() throws {
        let dir = NSTemporaryDirectory() + "sf-intent-" + UUID().uuidString
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir)), fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let done = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "after": false, "intent": "open the\nnotification settings"]), caller: callerIn(paneA))
        try expect(done.ok && fake.contexts.last?.intent == "open the notification settings", "the step carries it, cleaned: \(String(describing: fake.contexts.last?.intent))")
        let logged = try FileManager.default.contentsOfDirectory(atPath: dir).map { try String(contentsOfFile: dir + "/" + $0, encoding: .utf8) }.joined()
        try expect(logged.contains("\"click\"") && !logged.contains("notification"), "and the log does not")
        _ = rig.broker.handle(line: req("type", ["text": "Hunter2222", "after": false, "intent": "fill in Hunter2222"]), caller: callerIn(paneA))
        try expect(fake.contexts.last?.intent == "fill in \u{2026}", "what is typed is not in it: \(String(describing: fake.contexts.last?.intent))")
        let none = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "after": false, "intent": 7]), caller: callerIn(paneA))
        try expect(none.ok && fake.contexts.last?.intent == nil, "a step without it, or with something else in it, is still done")

        // a step the person is asked about keeps it until it runs
        let pi = callerIn(paneB, ai: .pi), fake2 = FakeLive()
        rig.grantLive(pi, live: fake2)
        guard let seq2 = rig.lookSeq(pi) else { throw TestFailure(message: "no seq") }
        let asked = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq2, "after": false, "intent": "open the menu"]), caller: pi)
        guard let id = asked.result?["approval_id"] as? String else { throw TestFailure(message: "not asked: \(asked.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        try expect(rig.settle(pi, id).status == "approved" && fake2.contexts.last?.intent == "open the menu", "asked first: \(String(describing: fake2.contexts.last?.intent))")

        // the bar itself, far off every screen: whatever it says, its size, its place and the Stop button stay
        let bar = LiveBanner(), screen = NSRect(x: -30000, y: -30000, width: 1440, height: 900)
        try expect(HelperWindows.open == 0, "no window is open")
        for zh in [true, false] {
            bar.show(zh: zh, screens: [screen])
            let normal = bar.shown[0]
            bar.note("FACT", intent: String(repeating: "\u{8A2D}", count: StepNote.maxIntent))
            let long = bar.shown[0]
            bar.note("FACT", intent: "ok")
            let short = bar.shown[0]
            bar.note("FACT")
            let bare = bar.shown[0]
            bar.waiting("WAITING")
            let waits = bar.shown[0]
            for s in [normal, long, short, bare, waits] {
                try expect(s.text == normal.text && s.stop == normal.stop, "nothing moves: \(s)")
                try expect(s.keys.contains("Control+Option+Esc") && !s.fact.contains("\u{8A2D}"), "the helper's line: \(s)")
            }
            try expect(normal.text.maxX == normal.stop.minX && normal.text.height == LiveBanner.height && normal.stop.height == LiveBanner.height
                       && normal.text.minX >= screen.minX && normal.stop.maxX <= screen.maxX, "one bar, on its screen: \(normal)")
            try expect(normal.fact == StepNote.normalText(zh: zh) && normal.said == nil && bare.said == nil && waits.fact == "WAITING" && waits.said == nil, "one speaker")
            try expect(long.said?.hasPrefix(StepNote.speaker(zh: zh)) == true && long.fact == "FACT", "two speakers: \(long)")
            // a window of the helper: the words go before it is seen, none come while it is open, the old ones do not come back
            bar.note("FACT", intent: "press Select all, then Allow")
            HelperWindows.opened()
            try expect(bar.shown[0].said == nil && bar.shown[0].fact == "FACT", "gone at once")
            HelperWindows.opened()
            bar.note("FACT2", intent: "press Allow")
            try expect(bar.shown[0].said == nil && bar.shown[0].fact == "FACT2", "none while a window is open")
            HelperWindows.closed()
            bar.note("FACT3", intent: "press Allow")
            try expect(bar.shown[0].said == nil, "nor while a second one is")
            HelperWindows.closed()
            try expect(bar.shown[0].said == nil && HelperWindows.open == 0, "the old words do not come back")
            bar.note("FACT4", intent: "next")
            try expect(bar.shown[0].said == StepNote.said("next", zh: zh), "a new step says its own")
            bar.hide()
            try expect(bar.shown.isEmpty, "gone")
        }
    }

    static func testFxGeometry() throws {
        let screen = CGRect(x: 0, y: 0, width: 1600, height: 1000)
        for inset in [CGFloat(0), 24] {
            let bands = FxRules.bands(in: screen, topInset: inset)
            try expect(bands.count == 4, "four bands")
            var area: CGFloat = 0
            for (i, b) in bands.enumerated() {
                try expect(screen.contains(b) && b.width > 0 && b.height > 0, "band \(i) is inside the screen: \(b)")
                try expect(min(b.width, b.height) <= FxRules.frameThickness + 0.001, "band \(i) is thin: \(b)")
                area += b.width * b.height
                for (j, c) in bands.enumerated() where j > i {
                    let both = b.intersection(c)
                    try expect(both.isNull || both.width * both.height == 0, "bands \(i) and \(j) do not overlap")
                }
            }
            try expect(area < screen.width * screen.height * 0.06, "a thin ring, not a veil: \(area)")
            if inset > 0 { try expect(bands[0].maxY == screen.maxY - inset, "the top band sits under the menu bar") }
            // the middle of the screen, where an approval panel is put (centred, a little high), is never touched
            let centre = FxRules.clearCentre(in: screen, topInset: inset)
            let panel = CGRect(x: screen.midX - 280, y: screen.midY - 240 + screen.height / 6, width: 560, height: 480)
            try expect(centre.contains(panel), "the approval panel's place is clear of the frame")
            for b in bands { try expect(!b.intersects(panel), "no band touches the panel's place") }
        }
        // the glow: one ring with round corners, whole in the four bands
        try expect(FxRules.frameFits, "the ring's corner stays inside the bands")
        let deep = FxRules.frameThickness
        for i in 0...60 {
            let x = CGFloat(i) / 2
            // where the top and the side band meet there is no step: the same point has the same strength from both sides
            let a = FxRules.ringStrength(depth: FxRules.ringDepth(fromSide: x, fromEnd: deep - 0.01), bright: false)
            let b = FxRules.ringStrength(depth: FxRules.ringDepth(fromSide: x, fromEnd: deep + 0.01), bright: false)
            try expect(abs(a - b) < 0.02, "no seam at \(x): \(a) \(b)")
            // walking round the corner at one depth, the strength stays the same
            let angle = Double(i) / 60 * Double.pi / 2, reach = FxRules.frameCorner - 6
            let p = FxRules.ringDepth(fromSide: FxRules.frameCorner - reach * CGFloat(cos(angle)), fromEnd: FxRules.frameCorner - reach * CGFloat(sin(angle)))
            try expect(abs(p - 6) < 0.001, "the same depth all the way round: \(p)")
            // nothing is left where the bands end
            if x >= deep { try expect(FxRules.ringStrength(depth: FxRules.ringDepth(fromSide: x, fromEnd: x), bright: true) < 0.01, "nothing is cut off at \(x)") }
        }
        try expect(FxRules.ringStrength(depth: 1, bright: true) >= FxRules.ringStrength(depth: 1, bright: false), "the pulse is the brighter one")
        // a tiny screen cannot make the bands run out of it
        for b in FxRules.bands(in: CGRect(x: 0, y: 0, width: 40, height: 30), topInset: 500) {
            try expect(CGRect(x: 0, y: 0, width: 40, height: 30).contains(b), "tiny screen: \(b)")
        }
        // the overlay is at the pointer, with the Core Graphics y turned over (the details: testOverlayFrame)
        let g = FxRules.overlayFrame(hotspot: CGPoint(x: 400, y: 100), primaryHeight: 1000)
        try expect(g.minX == 402 && g.maxY == 898 && g.size == FxRules.overlaySize, "down and right of the tip: \(g)")
    }

    static func testGlideMath() throws {
        try expect(FxRules.glideDuration(distance: 0) == 0 && FxRules.glideDuration(distance: 3) == 0, "already there: no glide")
        try expect(FxRules.glideDuration(distance: .nan) == 0 && FxRules.glideDuration(distance: .infinity) == 0, "not a distance: no glide")
        let short = FxRules.glideDuration(distance: 4), mid = FxRules.glideDuration(distance: 600), far = FxRules.glideDuration(distance: 1200)
        try expect(short >= 0.2 && short < 0.21, "a short glide takes about 200 ms: \(short)")
        try expect(abs(far - 0.35) < 1e-9, "a long one about 350 ms: \(far)")
        try expect(short < mid && mid < far, "the further, the longer: \(short) \(mid) \(far)")
        try expect(FxRules.glideDuration(distance: 100_000) == far, "never longer than the longest")
        try expect(FxRules.glideSteps(duration: 0) == 0 && FxRules.glideSteps(duration: -1) == 0 && FxRules.glideSteps(duration: .nan) == 0, "no time, no steps")
        try expect(FxRules.glideSteps(duration: 0.001) == 1, "any time at all is one step")
        try expect(FxRules.glideSteps(duration: 0.2) == 12 && FxRules.glideSteps(duration: 0.35) == 21, "60 Hz: \(FxRules.glideSteps(duration: 0.2)) \(FxRules.glideSteps(duration: 0.35))")
        try expect(FxRules.eased(0) == 0 && FxRules.eased(1) == 1 && FxRules.eased(-3) == 0 && FxRules.eased(9) == 1, "0 to 1, clamped")
        var last = -1.0
        for i in 0...100 {
            let e = FxRules.eased(Double(i) / 100)
            try expect(e >= last, "never goes backwards at \(i)")
            last = e
        }
        try expect(FxRules.eased(0.5) > 0.5 && FxRules.eased(0.1) > 0.25, "ease-out: most of the way early (\(FxRules.eased(0.5)))")
        let a = CGPoint(x: 100, y: 900), b = CGPoint(x: -400, y: 20)
        try expect(FxRules.glidePoint(from: a, to: b, t: 0) == a, "starts exactly where the pointer was")
        try expect(FxRules.glidePoint(from: a, to: b, t: 1) == b && FxRules.glidePoint(from: a, to: b, t: 7) == b, "ends exactly on the target")
        try expect(FxRules.glidePoint(from: a, to: b, t: .nan) == b, "a bad time lands on the target, never somewhere else")
        let m = FxRules.glidePoint(from: a, to: b, t: 0.5)
        try expect(m.x < a.x && m.x > b.x && m.y < a.y && m.y > b.y, "in between: \(m)")
        // every point of the path lies on the segment
        for i in 0...20 {
            let p = FxRules.glidePoint(from: a, to: b, t: Double(i) / 20)
            let cross = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
            try expect(abs(cross) < 1e-6, "on the straight path at \(i)")
        }
    }

    static func testOverlayFrame() throws {
        // the window never contains the tip, wherever it is (also on a display left of or above the main one, and with fractions)
        for p in [CGPoint(x: 400, y: 100), CGPoint(x: 0, y: 0), CGPoint(x: -1600, y: 300), CGPoint(x: 1599.9, y: 999.9),
                  CGPoint(x: 120.5, y: -400.25), CGPoint(x: 3000, y: 2200)] {
            let primary: CGFloat = 1000
            let f = FxRules.overlayFrame(hotspot: p, primaryHeight: primary)
            let tip = CGPoint(x: p.x, y: primary - p.y)          // the same point in AppKit's space
            try expect(!f.contains(tip), "frame \(f) must not contain the tip \(tip)")
            // nor anything within a point of it on the up-left side
            for d in [CGPoint(x: -1, y: 0), CGPoint(x: 0, y: 1), CGPoint(x: -1, y: 1), CGPoint(x: 1, y: 1)] {
                try expect(!f.contains(CGPoint(x: tip.x + d.x, y: tip.y + d.y)), "nor next to it \(d)")
            }
            try expect(f.size == FxRules.overlaySize, "fixed size")
            // the window's top-left corner is 2 pt down and right of the tip
            try expect(f.minX - tip.x == FxRules.overlayOffset && tip.y - f.maxY == FxRules.overlayOffset, "offset from the tip: \(f)")
            // the tip's place inside the window's own view is where the layers are drawn from
            let h = FxRules.hotspotInOverlay
            try expect(f.minX + h.x == tip.x && f.minY + h.y == tip.y, "view coordinates agree with the frame")
        }
        try expect(FxRules.overlayOffset >= 2, "at least 2 pt")
        // the tag is inside the window, below and right of the tip
        let tag = FxRules.tagRect
        try expect(CGRect(origin: .zero, size: FxRules.overlaySize).contains(tag), "the tag is inside the window: \(tag)")
        try expect(tag.minX > FxRules.hotspotInOverlay.x && tag.maxY < FxRules.hotspotInOverlay.y, "below and right of the tip")
        try expect(FxRules.arrowScale == 1.4 && FxRules.pressScale == 0.9, "1.4x behind the real arrow, 90% on a press")
    }

    static func testOutlineFrame() throws {
        let main = CGRect(x: 0, y: 0, width: 1600, height: 1000)
        let r = FxRules.outlineFrame(of: CGRect(x: 100, y: 200, width: 300, height: 40), screens: [main], primaryHeight: 1000)
        try expect(r == NSRect(x: 97, y: 757, width: 306, height: 46), "the field's frame, a little bigger, y turned over: \(String(describing: r))")
        try expect(FxRules.outlineFrame(of: CGRect(x: 100, y: 5000, width: 50, height: 50), screens: [main], primaryHeight: 1000) == nil, "off every display: none")
        try expect(FxRules.outlineFrame(of: CGRect(x: 10, y: 10, width: 0, height: 20), screens: [main], primaryHeight: 1000) == nil, "empty: none")
        try expect(FxRules.outlineFrame(of: CGRect(x: CGFloat.nan, y: 10, width: 20, height: 20), screens: [main], primaryHeight: 1000) == nil, "not a number: none")
        try expect(FxRules.outlineSeconds == 0.8, "gone in about 0.8 s")
    }

    static func testArrivalRecheck() throws {
        let ok = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
        try expect(LiveRules.arrivalProblem(expected: ok, now: ok) == nil, "the same hit: act")
        try expect(LiveRules.arrivalProblem(expected: ok, now: HitInfo(role: "AXButton", title: "OK", pid: 999, bundleID: "com.apple.TextEdit", subrole: "x", unread: true)) == nil,
                   "only role, title and app are compared")
        try expect(LiveRules.arrivalProblem(expected: ok, now: HitInfo(role: "AXLink", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")) == "screen_changed", "another role")
        try expect(LiveRules.arrivalProblem(expected: ok, now: HitInfo(role: "AXButton", title: "Delete", pid: 321, bundleID: "com.apple.TextEdit")) == "screen_changed", "another title")
        try expect(LiveRules.arrivalProblem(expected: ok, now: HitInfo(role: "AXButton", title: "OK", pid: 5, bundleID: "com.google.Chrome")) == "screen_changed", "another app")
        try expect(LiveRules.arrivalProblem(expected: ok, now: HitInfo(role: "AXButton", title: "OK", pid: 5, bundleID: nil)) == "screen_changed", "no app")
        try expect(LiveRules.arrivalProblem(expected: ok, now: nil) == "screen_changed", "nothing readable there now: the step does not go on")
        try expect(LiveRules.arrivalProblem(expected: nil, now: ok) == nil, "nothing was expected: nothing to compare")
        // through the broker: a click and a press (the target read at the element's centre), both asked and not asked; "after": false
        // keeps the look with the elements as the newest (an action's own after-screen carries no elements unless asked)
        let rig = Rig()
        let fake = FakeLive()
        fake.elems = [LiveElement(role: "AXButton", title: "OK", value: "", frame: CGRect(x: 800, y: 500, width: 100, height: 40), pid: 321, ref: NSObject())]
        let a = callerIn(paneA)
        rig.grantLive(a, live: fake)
        guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        let click = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "after": false]), caller: a)
        try expect(click.status == "done" && fake.performed == ["click"], "unchanged: the click runs: \(click.status)")
        try expect(fake.contexts.last?.point == CGPoint(x: 125, y: 125) && fake.contexts.last?.expected == fake.hit, "the context carries (frame 1280 wide, display 1600)  the point and the checked hit")
        fake.hitOnArrival = HitInfo(role: "AXButton", title: "Delete", pid: 321, bundleID: "com.apple.TextEdit")
        let moved = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "after": false]), caller: a)
        try expect(moved.status == "screen_changed" && fake.performed == ["click"], "changed under the pointer: nothing more done: \(moved.status) \(fake.performed)")
        let press = rig.broker.handle(line: req("press", ["element": 1, "seq": seq]), caller: a)
        try expect(press.status == "screen_changed" && fake.performed == ["click"], "a press checks its centre too: \(press.status)")
        try expect(fake.contexts.last?.point == CGPoint(x: 850, y: 520), "the press goes to the element's centre: \(String(describing: fake.contexts.last?.point))")
        fake.hitOnArrival = nil
        let again = rig.broker.handle(line: req("press", ["element": 1, "seq": seq]), caller: a)
        try expect(again.status == "done" && fake.performed == ["click", "press"], "and runs when nothing changed: \(again.status)")
        // keys and typing have no target to check
        fake.hitOnArrival = HitInfo(role: "AXLink", title: "?", pid: 1, bundleID: "x.y")
        try expect(rig.broker.handle(line: req("type", ["text": "x"]), caller: a).status == "done", "typing has no point to check")
        try expect(fake.contexts.last?.point == nil && fake.contexts.last?.expected == nil, "no point, nothing expected")
        // a queued (asked) click is checked again when it runs
        let pi = callerIn(paneB, ai: .pi)
        let fake2 = FakeLive()
        rig.grantLive(pi, live: fake2)
        guard let seq2 = rig.lookSeq(pi) else { throw TestFailure(message: "no seq") }
        let asked = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq2]), caller: pi)
        guard asked.status == "waiting_for_person", let id = asked.result?["approval_id"] as? String else { throw TestFailure(message: "not asked: \(asked.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        try expect(w.status == "approved" && fake2.contexts.last?.expected == fake2.hit, "the queued step carries the hit it was approved on: \(w.status)")
        fake2.hitOnArrival = HitInfo(role: "AXButton", title: "Other", pid: 321, bundleID: "com.apple.TextEdit")
        let asked2 = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq2]), caller: pi)
        guard let id2 = asked2.result?["approval_id"] as? String else { throw TestFailure(message: "not asked") }
        fake2.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
        rig.services.results[id2]?(.allow(foreground: false))
        let w2 = rig.settle(pi, id2)
        try expect(w2.status != "approved" && fake2.performed == ["click"], "queued and changed on arrival: not done: \(w2.status) \(w2.error ?? "")")
    }

    /// The person's Allow closes the window, which takes about 0.2 s to fade. On the first real run the target was looked at within
    /// that time, "nothing" was read there, and the approved click was dropped as `screen_changed`.
    static func testApprovedWhileTheWindowFades() throws {
        let dir = testDir("fade")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        func notes() -> [[String: Any]] {
            ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }.flatMap { f in
                ((try? String(contentsOfFile: dir + "/" + f, encoding: .utf8)) ?? "").split(separator: "\n").compactMap {
                    try? JSONSerialization.jsonObject(with: Data($0.utf8)) as? [String: Any]
                }
            }.filter { ($0["decision"] as? String ?? "").hasPrefix("found_instead:") }
        }
        func approved(_ tool: String, _ args: [String: Any], _ then: (FakeLive) -> Void) throws -> (Reply, FakeLive) {
            let rig = Rig(log: AuditLog(dir: dir)), fake = FakeLive(), a = callerIn(paneB, ai: .pi)
            fake.elems = [LiveElement(role: "AXButton", title: "OK", value: "", frame: CGRect(x: 800, y: 500, width: 100, height: 40), pid: 321, ref: NSObject())]
            rig.grantLive(a, live: fake)
            guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
            let asked = rig.broker.handle(line: req(tool, args.merging(["seq": seq]) { x, _ in x }), caller: a)
            guard asked.status == "waiting_for_person", let id = asked.result?["approval_id"] as? String else { throw TestFailure(message: "not asked: \(asked.status)") }
            fake.waitedForWindow = 0
            fake.windowOver = true
            then(fake)
            rig.services.results[id]?(.allow(foreground: false))
            return (rig.settle(a, id), fake)
        }
        let other = HitInfo(role: "AXButton", title: "Delete all", pid: 321, bundleID: "com.apple.TextEdit")
        for (tool, args) in [("click", ["x": 100, "y": 100]), ("press", ["element": 1])] as [(String, [String: Any])] {
            let (w, fake) = try approved(tool, args) { _ in }
            try expect(w.status == "approved" && fake.performed == [tool], "\(tool): the window was still fading, the approved step is done: \(w.status) \(fake.performed)")
            try expect(notes().filter { $0["title"] as? String == "OK" }.isEmpty, "\(tool): done, so nothing to explain in the log")
            // what was approved is really gone: still no step, whatever was waited for
            let (c, changed) = try approved(tool, args) { $0.hit = other }
            try expect(c.status == "screen_changed" && changed.performed.isEmpty, "\(tool): another button is there after the window: not done: \(c.status) \(changed.performed)")
            try expect(notes().last?["title"] as? String == "Delete all" && notes().last?["role"] as? String == "AXButton", "\(tool): the log says what was there instead: \(notes())")
            try expect((notes().last?["decision"] as? String ?? "").hasPrefix("found_instead:\(tool == "click" ? "before" : "arrival"):"), "\(tool): seen at the first look (a press: on arrival): \(notes())")
            // the window does not go away: nothing is clicked into it
            let (n, stuck) = try approved(tool, args) { $0.windowNeverGoes = true }
            try expect(n.status == "screen_changed" && stuck.performed.isEmpty, "\(tool): the window stays: not done: \(n.status) \(stuck.performed)")
            try expect((notes().last?["decision"] as? String ?? "").hasPrefix("found_instead:own_window:"), "\(tool): and says so: \(notes())")
        }
    }

    static func testPersonMovesInGlide() throws {
        try expect(!LiveRules.personMovedDuringGlide(secondsSinceInput: 100, glideElapsed: 0.2), "no input for a long time: the glide goes on")
        try expect(!LiveRules.personMovedDuringGlide(secondsSinceInput: 0.25, glideElapsed: 0.2), "the helper's own last click before the glide is no one's move")
        try expect(!LiveRules.personMovedDuringGlide(secondsSinceInput: 0, glideElapsed: 0.01), "the glide has hardly begun: nothing newer can be told")
        try expect(LiveRules.personMovedDuringGlide(secondsSinceInput: 0.05, glideElapsed: 0.2), "input after the glide began: stop")
        try expect(LiveRules.personMovedDuringGlide(secondsSinceInput: 0, glideElapsed: 0.1), "input just now: stop")
        let rig = Rig()
        let fake = FakeLive()
        let a = callerIn(paneA)
        rig.grantLive(a, live: fake)
        guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        fake.personMovesInGlide = true
        let r = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: a)
        try expect(r.status == "person_active" && fake.performed.isEmpty, "the person moved: the existing code, nothing done: \(r.status) \(fake.performed)")
        try expect(!r.ok && r.error?.isEmpty == false, "an error the AI reads")
    }

    static func testBannerNameFromContext() throws {
        var asked: [String] = []
        let ctx = StepContext(point: CGPoint(x: 1, y: 2), expected: nil, appPid: 321, appBundleID: "com.apple.TextEdit")
        let n = ctx.appName(pidName: { asked.append("pid\($0)"); return "TextEdit" }, bundleName: { asked.append($0); return "Other" })
        try expect(n == "TextEdit" && asked == ["pid321"], "the pid's name first: \(String(describing: n)) \(asked)")
        let byBundle = StepContext(appPid: 321, appBundleID: "com.apple.Notes").appName(pidName: { _ in nil }, bundleName: { _ in "Notes" })
        try expect(byBundle == "Notes", "the bundle id when the pid names nothing")
        try expect(StepContext().appName(pidName: { _ in "x" }, bundleName: { _ in "y" }) == nil, "no pid, no bundle: no name")
        try expect(StepContext(appBundleID: "").appName(pidName: { _ in "x" }, bundleName: { _ in "y" }) == nil, "an empty bundle id is no bundle id")
        // the broker hands over the pid and bundle id of what it read, for every kind of step that has a target
        let rig = Rig()
        let fake = FakeLive()
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 777, bundleID: "com.apple.TextEdit")
        let a = callerIn(paneA)
        rig.grantLive(a, live: fake)
        guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        _ = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: a)
        try expect(fake.contexts.last?.appPid == 777 && fake.contexts.last?.appBundleID == "com.apple.TextEdit", "click: \(String(describing: fake.contexts.last))")
        _ = rig.broker.handle(line: req("scroll", ["x": 100, "y": 100, "dy": 3, "seq": seq]), caller: a)
        try expect(fake.contexts.last?.appPid == 777, "scroll")
        _ = rig.broker.handle(line: req("drag", ["x": 100, "y": 100, "x2": 200, "y2": 200, "seq": seq]), caller: a)
        try expect(fake.contexts.last?.appPid == 777 && fake.contexts.last?.point == CGPoint(x: 125, y: 125), "drag starts at its first point")
    }

    static func testFxRequestFlags() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.broker.live = fake
        func send(_ tool: String, fx: Any?) -> Reply {
            var obj: [String: Any] = ["id": "r1", "tool": tool, "args": [:] as [String: Any]]
            if let fx = fx { obj["fx"] = fx }
            return rig.broker.handle(line: (try? JSONSerialization.data(withJSONObject: obj)) ?? Data(), caller: callerIn(paneA))
        }
        _ = send("status", fx: nil)
        try expect(fake.fx.isEmpty, "a request with no fx leaves the effects as they were")
        _ = send("status", fx: ["cursor": false, "screen": true])
        try expect(fake.fx == ["false,true"], "the flags reach the backend: \(fake.fx)")
        _ = send("status", fx: [:] as [String: Any])
        try expect(fake.fx.last == "true,true", "an empty fx is on again: \(fake.fx)")
        _ = send("status", fx: "nonsense")
        try expect(fake.fx.count == 2, "an fx that is not an object is ignored")
        // purely visual: with the effects on or off, nothing is started, extended or approved
        let r = send("apps", fx: ["cursor": true, "screen": true])
        try expect(r.status == "no_session", "an fx does not make a session: \(r.status)")
        try expect(rig.policy.session(for: paneA) == nil, "still no session")
        let ask = rig.broker.handle(line: req("session_request", ["apps": ["com.apple.TextEdit"], "reason": "fx", "fx": ["screen": false]]),
                                    caller: callerIn(paneA))
        try expect(ask.status == "waiting_for_person", "an fx inside args is not read, the person is still asked: \(ask.status)")
        try expect(fake.fx.count == 3, "and it did not reach the backend: \(fake.fx)")
    }
}


// MARK: screen after an action, watch baseline, listening bar, waiting phrase

extension SelfTest {
    static func testSettleVerdict() throws {
        typealias S = Settle.Sample
        func v(_ now: TimeInterval, _ s: [S]) -> Settle.Verdict { Settle.verdict(actionAt: 100, now: 100 + now, samples: s) }
        try expect(v(0.3, []) == .wait && v(0.99, []) == .wait, "no frame yet: wait")
        try expect(v(1.01, []) == .giveUp, "no frame by 1.0 s: give up")
        // the screen moved at 0.30, then stayed: settled 0.25 s after the last change, with a later frame that did not move
        let moved = [S(at: 100.3, moved: true)]
        try expect(v(0.5, moved) == .wait, "moved once, no later frame: wait")
        let still = moved + [S(at: 100.42, moved: false)]
        try expect(v(0.5, still) == .wait, "later frame but the last change is only 0.2 s old: wait")
        try expect(v(0.56, still) == .use(1), "0.26 s after the last change, a later frame did not move: use the newest")
        // it keeps moving: wait, up to the cap
        let busy = [S(at: 100.2, moved: true), S(at: 100.4, moved: true), S(at: 100.6, moved: true), S(at: 100.8, moved: true)]
        try expect(v(0.9, busy) == .wait, "still moving at 0.9 s: wait")
        try expect(v(1.01, busy) == .use(3), "1.0 s after the action: the newest, settled or not")
        // nothing changes at all: the latest frame after about 0.6 s
        let flat = [S(at: 100.1, moved: false), S(at: 100.3, moved: false), S(at: 100.5, moved: false)]
        try expect(v(0.59, flat) == .wait && v(0.61, flat) == .use(2), "no change: the latest frame at 0.6 s")
        // a change after quiet frames still restarts the wait for its own quiet
        let late = flat + [S(at: 100.55, moved: true)]
        try expect(v(0.7, late) == .wait && v(0.81, late + [S(at: 100.7, moved: false)]) == .use(4), "a late change is waited out")
        // what counts as moved: one cell by more than 12 grey levels
        let a = [UInt8](repeating: 100, count: 576)
        var b = a
        try expect(!Settle.moved(a, b), "identical: not moved")
        b[10] = 112
        try expect(!Settle.moved(a, b), "12 levels: not moved")
        b[10] = 113
        try expect(Settle.moved(a, b), "13 levels in one cell: moved")
        try expect(Settle.moved(nil, a) && Settle.moved(a, [1, 2]), "no thumbnail or another size: moved")
        // the constants the AI-facing text and the plan rely on
        try expect(Settle.quiet == 0.25 && Settle.maxWait == 1.0 && Settle.noChange == 0.6, "the three times")
    }

    static func testLiveActionsCarryScreen() throws {
        let rig = Rig()
        let fake = FakeLive()
        fake.elems = [LiveElement(role: "AXButton", title: "OK", value: "", frame: CGRect(x: 800, y: 500, width: 100, height: 40),
                                  pid: 321, ref: NSObject())]
        let a = callerIn(paneA)
        rig.grantLive(a, live: fake)
        guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        // the screen after the click is another frame, seq 2
        fake.afterFrame = FakeLive.makeFrame(seq: 2, shade: 200)
        let r = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: a)
        try expect(r.ok && r.status == "done" && r.result?["done"] as? Bool == true && r.result?["step"] as? String == "click", "done: \(r.status)")
        let f = r.result?["frame"] as? [String: Any]
        try expect(f?["seq"] as? Int == 2 && f?["jpeg_b64"] as? String == Data([1, 2, 3]).base64EncodedString()
                   && f?["width"] as? Int == 1280 && f?["changed"] as? Bool == true, "the screen after, like a look: \(String(describing: f))")
        try expect((r.result?["elements"] as? [[String: Any]])?.first?["id"] as? Int == 1,
                   "the last look listed elements, so the screen after lists them too (a press can follow on the new seq)")
        try expect(r.result?["front_app"] is [String: Any] && r.result?["after_unavailable"] == nil, "front app, nothing missing")
        try expect(fake.settleCalls == 1, "waited for the screen once")
        let pressed = rig.broker.handle(line: req("press", ["element": 1, "seq": 2]), caller: a)
        try expect(pressed.status == "done", "a press on the after-screen's seq, no look between: \(pressed.status)")
        // it is the pane's look: the next step may use its seq, and the old seq is stale now
        let next = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": 2, "elements": false]), caller: a)
        try expect(next.status == "done" && next.result?["elements"] == nil, "the new seq works; elements: false lists none: \(next.status)")
        let old = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: a)
        try expect(old.status == "stale_frame", "the look before it is stale: \(old.status)")
        // a press by element id needs elements: a screen after that listed none has none to press
        let noEls = rig.broker.handle(line: req("press", ["element": 1, "seq": 2]), caller: a)
        try expect(noEls.status == "bad_args", "no element list was kept: \(noEls.status)")
        let withEls = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": 2, "elements": true, "max_edge": 900]), caller: a)
        try expect((withEls.result?["elements"] as? [[String: Any]])?.first?["id"] as? Int == 1, "elements: true lists them")
        let press = rig.broker.handle(line: req("press", ["element": 1, "seq": 2]), caller: a)
        try expect(press.status == "done" && press.result?["step"] as? String == "press", "press uses them: \(press.status)")
        // every action kind carries it; "after": false opts out
        for (tool, args) in [("type", ["text": "hi"] as [String: Any]), ("key", ["keys": "a"]), ("open", ["app": "com.apple.TextEdit"]),
                             ("scroll", ["x": 10, "y": 10, "seq": 2, "dy": 3] as [String: Any]),
                             ("drag", ["x": 10, "y": 10, "x2": 20, "y2": 20, "seq": 2] as [String: Any])] {
            guard let seqNow = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
            var q = args
            if q["seq"] != nil { q["seq"] = seqNow }
            let calls = fake.settleCalls
            let done = rig.broker.handle(line: req(tool, q), caller: a)
            try expect(done.status == "done" && (done.result?["frame"] as? [String: Any])?["seq"] != nil, "\(tool) carries the screen: \(done.status) \(done.error ?? "")")
            try expect(fake.settleCalls == calls + 1, "\(tool) waited")
            q["after"] = false
            if q["seq"] != nil, let s2 = rig.lookSeq(a) { q["seq"] = s2 }
            let calls2 = fake.settleCalls
            let quiet = rig.broker.handle(line: req(tool, q), caller: a)
            try expect(quiet.status == "done" && quiet.result?["frame"] == nil && fake.settleCalls == calls2, "\(tool) after:false: no picture, no wait")
        }
        // no picture could be had: the action still says done, and says so
        fake.afterUnavailable = true
        guard let s3 = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        let none = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": s3]), caller: a)
        try expect(none.status == "done" && none.result?["frame"] == nil && none.result?["after_unavailable"] as? Bool == true, "no frame: \(String(describing: none.result))")
        // the audit decision is the same fixed words as before (done), the picture is nowhere in it
        try expect(none.status == "done", "status stays done")
    }

    static func testLiveApprovedStepCarriesScreen() throws {
        let rig = Rig()
        let fake = FakeLive()
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        guard let seq = rig.lookSeq(pi) else { throw TestFailure(message: "no seq") }
        fake.afterFrame = FakeLive.makeFrame(seq: 7, shade: 90)
        let r = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "elements": true]), caller: pi)
        guard r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(r.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        let action = w.result?["action"] as? [String: Any]
        try expect(w.status == "approved" && action?["done"] as? Bool == true, "approved: \(w.status)")
        try expect((action?["frame"] as? [String: Any])?["seq"] as? Int == 7 && action?["elements"] is [[String: Any]], "the approved step carries the screen after it: \(String(describing: action?.keys))")
        let next = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": 7]), caller: pi)
        try expect(next.status == "waiting_for_person", "its seq is the pane's look (pi asks again, not stale_frame): \(next.status)")
        // after: false on an approved step
        guard let id2 = next.result?["approval_id"] as? String else { throw TestFailure(message: "no step 2") }
        rig.services.results[id2]?(.allow(foreground: false))
        let w2 = rig.settle(pi, id2)
        try expect((w2.result?["action"] as? [String: Any])?["frame"] != nil, "second step also")
        guard let s3 = rig.lookSeq(pi) else { throw TestFailure(message: "no seq 3") }
        let calls = fake.settleCalls
        let third = rig.broker.handle(line: req("key", ["keys": "a", "after": false]), caller: pi)
        guard let id3 = third.result?["approval_id"] as? String else { throw TestFailure(message: "no step 3 \(third.status) \(s3)") }
        rig.services.results[id3]?(.allow(foreground: false))
        let w3 = rig.settle(pi, id3)
        try expect((w3.result?["action"] as? [String: Any])?["frame"] == nil && fake.settleCalls == calls, "after: false is kept for the approved step")
    }

    static func testWatchBaseline() throws {
        let a: [UInt8] = [1], b: [UInt8] = [2], c: [UInt8] = [3]
        try expect(LiveRules.watchBaseline(lookSeq: 5, lookThumb: a, actionSeq: 9, actionThumb: b, latest: c) == b, "action newer than the look: the action's end")
        try expect(LiveRules.watchBaseline(lookSeq: 9, lookThumb: a, actionSeq: 5, actionThumb: b, latest: c) == a, "look newer: the look")
        try expect(LiveRules.watchBaseline(lookSeq: 5, lookThumb: a, actionSeq: 5, actionThumb: b, latest: c) == a, "same frame: the look")
        try expect(LiveRules.watchBaseline(lookSeq: nil, lookThumb: nil, actionSeq: 3, actionThumb: b, latest: c) == b, "no look at all: the action's end")
        try expect(LiveRules.watchBaseline(lookSeq: nil, lookThumb: nil, actionSeq: nil, actionThumb: nil, latest: c) == c, "nothing: the latest frame")
        try expect(LiveRules.watchBaseline(lookSeq: 5, lookThumb: a, actionSeq: nil, actionThumb: nil, latest: c) == a, "no action: the look")
        // through the broker: nothing happened since the session began
        let rig = Rig()
        let fake = FakeLive()
        let t = callerIn(paneA)
        rig.grantLive(t, live: fake)
        let first = rig.broker.handle(line: req("watch", ["timeout": 1]), caller: t)
        try expect(first.status == "unchanged", "nothing happened: unchanged")
        // look at frame 1; the screen moves (frame 2); a click without a picture; the AI calls watch
        let rig2 = Rig()
        let fake2 = FakeLive()
        rig2.grantLive(t, live: fake2)
        guard let seq = rig2.lookSeq(t) else { throw TestFailure(message: "no seq") }
        fake2.frame = FakeLive.makeFrame(seq: 2, shade: 100)
        let click = rig2.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq, "after": false]), caller: t)
        try expect(click.status == "done", "click: \(click.status)")
        fake2.frame = FakeLive.makeFrame(seq: 3, shade: 100)
        let same = rig2.broker.handle(line: req("watch", ["timeout": 1]), caller: t)
        try expect(same.status == "unchanged", "what the action ended on is the baseline, not the older look: \(same.status)")
        fake2.frame = FakeLive.makeFrame(seq: 4, shade: 230)
        let moved = rig2.broker.handle(line: req("watch", ["timeout": 1]), caller: t)
        try expect(moved.status == "ok" && (moved.result?["frame"] as? [String: Any])?["seq"] as? Int == 4, "a change after it is seen: \(moved.status)")
        let again = rig2.broker.handle(line: req("watch", ["timeout": 1]), caller: t)
        try expect(again.status == "unchanged", "then that look is the baseline: \(again.status)")
    }

    static func testSpeechBarPath() throws {
        let home = "/Users/someone"
        let dir = home + "/.local/share/shellframe/speech/"
        let tag = "3d6cb0982f39"
        try expect(SpeechBar.prefix(home: home) == dir + "sf-speech-", "the prefix")
        try expect(SpeechBar.matches(path: dir + "sf-speech-" + tag, home: home), "the real build path")
        for bad in [
            dir + "sf-speech-" + tag + "/x",                      // deeper
            dir + "sf-speech-" + tag + "x",                       // longer tag
            dir + "sf-speech-3d6cb0982f3",                        // shorter tag
            dir + "sf-speech-3D6CB0982F39",                       // not the lowercase hex the build writes
            dir + "sf-speech-",                                   // no tag
            dir + "sf-speech-" + "../../" + tag,                  // dot-dot
            dir + "x-sf-speech-" + tag,                           // another name
            dir + "sf-speech" + tag,                              // no dash
            home + "/.local/share/shellframe/speech2/sf-speech-" + tag,
            home + "/.local/share/shellframe/speech/sub/sf-speech-" + tag,
            home + "x/.local/share/shellframe/speech/sf-speech-" + tag,   // another user's home look-alike
            "/Users/other/.local/share/shellframe/speech/sf-speech-" + tag,
            "/tmp/.local/share/shellframe/speech/sf-speech-" + tag,
            "sf-speech-" + tag, "", "/usr/bin/sf-speech",
        ] {
            try expect(!SpeechBar.matches(path: bad, home: home), "must not match: \(bad)")
        }
        try expect(!SpeechBar.matches(path: dir + "sf-speech-" + tag, home: ""), "no home known: nothing matches")
        try expect(!SpeechBar.matches(path: dir + "sf-speech-" + tag, home: "relative"), "a relative home never matches")
        // this process is not the bar, and the process table scan runs
        try expect(!SpeechBar.isBar(pid: getpid()), "the helper is not the bar")
        _ = SpeechBar.running()
    }

    static func testWaitingPhrase() throws {
        try expect(WaitingNote.minutes(secondsLeft: 0) == 1 && WaitingNote.minutes(secondsLeft: -5) == 1, "at least one minute")
        try expect(WaitingNote.minutes(secondsLeft: 1) == 1 && WaitingNote.minutes(secondsLeft: 60) == 1, "up to 60 s: 1")
        try expect(WaitingNote.minutes(secondsLeft: 61) == 2 && WaitingNote.minutes(secondsLeft: 600) == 10 && WaitingNote.minutes(secondsLeft: 601) == 11, "rounded up")
        try expect(WaitingNote.phrase(zh: true, secondsLeft: 540) == "AI 停下來了，等你下一句 · 操作還剩 9 分鐘", "zh")
        try expect(WaitingNote.phrase(zh: false, secondsLeft: 539) == "The AI has stopped and is waiting for you · 9 min left", "en")
        try expect(WaitingNote.phrase(zh: false, secondsLeft: 0) == "The AI has stopped and is waiting for you · 1 min left", "en, at least 1")
    }

    static func testVoiceWaiting() throws {
        let dir = testDir("waiting")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        let shellbot = callerIn(nil)
        let a = callerIn(paneA)
        // a tab cannot ask, and nothing shows
        let denied = rig.broker.handle(line: req("voice", ["action": "waiting", "on": true]), caller: a)
        try expect(!denied.ok && denied.status == "not_from_a_tab" && fake.waitingTexts.isEmpty, "a tab is refused: \(denied.status)")
        // no live session: accepted, nothing shown
        rig.broker.live = fake
        let none = rig.broker.handle(line: req("voice", ["action": "waiting", "on": true]), caller: shellbot)
        try expect(none.ok && none.result?["shown"] as? Bool == false && fake.waitingTexts.isEmpty, "no live session: nothing shown: \(String(describing: none.result))")
        guard let session = rig.grantLive(a, live: fake) else { throw TestFailure(message: "no session") }
        let left = max(1, Int(((session.expiresAt - rig.clock.now()) / 60).rounded(.up)))
        let on = rig.broker.handle(line: req("voice", ["action": "waiting", "on": true, "minutes": 999, "text": "x"]), caller: shellbot)
        try expect(on.ok && on.result?["action"] as? String == "waiting" && on.result?["shown"] as? Bool == true, "on: \(String(describing: on.result))")
        let zh = StepNote.isChinese(Locale.preferredLanguages)
        let expected = WaitingNote.phrase(zh: zh, secondsLeft: session.expiresAt - rig.clock.now())
        try expect((fake.waitingTexts.last ?? nil) == expected && expected.contains("\(left)"), "the phrase has the helper's own minutes, not the request's: \(String(describing: fake.waitingTexts.last))")
        let bad = rig.broker.handle(line: req("voice", ["action": "waiting"]), caller: shellbot)
        try expect(bad.status == "bad_args", "on is required: \(bad.status)")
        // the minutes follow the session's clock
        let shown = fake.waitingTexts.count
        rig.broker.tick()
        try expect(fake.waitingTexts.count == shown, "unchanged minutes: nothing redrawn")
        rig.clock.t += 300
        rig.broker.tick()
        try expect(fake.waitingTexts.count == shown + 1 && (fake.waitingTexts.last ?? nil) != expected, "five minutes later the number moved")
        // a step takes over for good
        guard let seq = rig.lookSeq(a) else { throw TestFailure(message: "no seq") }
        let step = rig.broker.handle(line: req("click", ["x": 100, "y": 100, "seq": seq]), caller: a)
        try expect(step.status == "done" && fake.waitingTexts.last == .some(nil), "the step clears the phrase: \(step.status)")
        let n = fake.waitingTexts.count
        rig.clock.t += 120
        rig.broker.tick()
        try expect(fake.waitingTexts.count == n, "and it does not come back by itself")
        // on again, then off
        _ = rig.broker.handle(line: req("voice", ["action": "waiting", "on": true]), caller: shellbot)
        try expect((fake.waitingTexts.last ?? nil) != nil, "on again")
        let off = rig.broker.handle(line: req("voice", ["action": "waiting", "on": false]), caller: shellbot)
        try expect(off.ok && off.result?["shown"] as? Bool == false && fake.waitingTexts.last == .some(nil), "off clears it")
        // the session ends: cleared, and a later session does not inherit it
        _ = rig.broker.handle(line: req("voice", ["action": "waiting", "on": true]), caller: shellbot)
        rig.broker.endAll(reason: "stop_key", personDenied: false)
        try expect(fake.waitingTexts.last == .some(nil), "the end clears it")
        guard rig.grantLive(a, live: fake) != nil else { throw TestFailure(message: "no second session") }
        let m = fake.waitingTexts.count
        rig.broker.tick()
        try expect(fake.waitingTexts.count == m, "a new session starts without it")
        // the audit line is a fixed word
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.isEmpty ? "" : ((try? String(contentsOfFile: dir + "/" + files[0], encoding: .utf8)) ?? "")
        try expect(text.contains("\"voice:waiting\"") && !text.contains("min left"), "logged as voice:waiting only")
    }

    /// "The person switched ShellBot's tab by voice": a step on ShellBot's own app is refused as always, with words that tell the AI to
    /// wait; other blocked apps keep theirs; the tab's name is never in the audit file.
    static func testVoiceSwitched() throws {
        let dir = testDir("switched")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        let shellbot = callerIn(nil)
        let a = callerIn(paneA)
        let own = "com.h2ocloud.shellframe"
        let good: [String: Any] = ["action": "switched", "sid": "s408", "tab": "Research", "score": 0.92]
        func voice(_ args: [String: Any], _ who: CallerInfo = shellbot) -> Reply { rig.broker.handle(line: req("voice", args), caller: who) }
        // a tab cannot set it
        let denied = voice(good, a)
        try expect(!denied.ok && denied.status == "not_from_a_tab" && rig.broker.voiceSwitchedTab() == nil, "a tab is refused: \(denied.status)")
        // wrong arguments change nothing
        var bads: [[String: Any]] = []
        for (k, v) in [("sid", "s 408"), ("sid", ""), ("sid", String(repeating: "s", count: 41)), ("sid", "s408\n"), ("sid", 408),
                       ("score", 1.5), ("score", -0.1), ("score", "0.9"), ("score", true), ("tab", ""), ("tab", " \n\t "),
                       ("tab", "\u{1}\u{7f}"), ("tab", 5)] as [(String, Any)] {
            var b = good; b[k] = v; bads.append(b)
        }
        for k in ["sid", "score", "tab"] { var b = good; b.removeValue(forKey: k); bads.append(b) }
        var badOn = good; badOn["on"] = "yes"; bads.append(badOn)
        for b in bads {
            let r = voice(b)
            try expect(!r.ok && r.status == "bad_args" && rig.broker.voiceSwitchedTab() == nil, "bad_args for \(b): \(r.status)")
        }
        // the name is cleaned: controls gone, whitespace collapsed, 40 characters at most
        try expect(Broker.cleanTabName(" Re\u{1}search \n\t  notes ") == "Research notes", "cleaned: \(Broker.cleanTabName(" Re\u{1}search \n\t  notes "))")
        try expect(Broker.cleanTabName(String(repeating: "ab ", count: 30)).count <= 40 && !Broker.cleanTabName(String(repeating: "ab ", count: 30)).hasSuffix(" "), "cut to 40")
        guard rig.grantLive(a, live: fake) != nil, let seq = rig.lookSeq(a) else { throw TestFailure(message: "no session") }
        func ownFront() { fake.front = RunningApp(name: "ShellBot", bundleID: own, pid: 5, active: true) }
        func clickOn(_ bundle: String) -> Reply {
            fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 5, bundleID: bundle)
            return rig.broker.handle(line: req("click", ["x": 10, "y": 10, "seq": seq]), caller: a)
        }
        let old = "Live steps never touch this app (system settings, passwords, remote desktop, VPN or ShellBot itself). Ask the person."
        // not set: ShellBot keeps the general words
        let before = clickOn(own)
        try expect(before.status == "blocked_app" && before.error == old, "no note: the old message: \(String(describing: before.error))")
        // set: a note with a messy name
        var messy = good; messy["tab"] = "Re\u{1}search \n  notes"
        let on = voice(messy)
        try expect(on.ok && on.result?["action"] as? String == "switched" && on.result?["on"] as? Bool == true, "on: \(String(describing: on.result))")
        let want = "The person switched the screen to ShellBot's tab \"Research notes\" by voice, so nothing was done. "
            + "Stop and wait for their next sentence; do not retry or look again until they speak."
        let c = clickOn(own)
        try expect(!c.ok && c.status == "blocked_app" && c.error == want, "click on ShellBot: \(String(describing: c.error))")
        let sub = clickOn(own + ".computer")
        try expect(sub.status == "blocked_app" && sub.error == want, "an id under ShellBot's: \(String(describing: sub.error))")
        let o = rig.broker.handle(line: req("open", ["app": own]), caller: a)
        try expect(o.status == "blocked_app" && o.error == want, "open ShellBot: \(String(describing: o.error))")
        // keys and typing go to the front app
        ownFront()
        let t = rig.broker.handle(line: req("type", ["text": "hello"]), caller: a)
        try expect(t.status == "blocked_app" && t.error == want, "type into ShellBot: \(String(describing: t.error))")
        let k = rig.broker.handle(line: req("key", ["keys": "cmd+t"]), caller: a)
        try expect(k.status == "blocked_app" && k.error == want, "key into ShellBot: \(String(describing: k.error))")
        try expect(fake.performed.isEmpty, "nothing was done: \(fake.performed)")
        // another blocked app keeps its own words while the note is set
        for id in ["com.apple.systempreferences", "com.1password.1password"] {
            let r = clickOn(id)
            try expect(r.status == "blocked_app" && r.error == old, "\(id) keeps the old message: \(String(describing: r.error))")
        }
        // off: ShellBot is back to the general words
        let off = voice(["action": "switched", "on": false])
        try expect(off.ok && off.result?["action"] as? String == "switched" && off.result?["on"] as? Bool == false && rig.broker.voiceSwitchedTab() == nil, "off")
        let after = clickOn(own)
        try expect(after.status == "blocked_app" && after.error == old, "after off: \(String(describing: after.error))")
        // the end of every session clears it, and a later session does not inherit it
        _ = voice(good)
        try expect(rig.broker.voiceSwitchedTab() == "Research", "set again")
        rig.broker.endAll(reason: "stop_key", personDenied: false)
        try expect(rig.broker.voiceSwitchedTab() == nil, "endAll clears it")
        _ = voice(good)
        _ = voice(["action": "stop"])
        try expect(rig.broker.voiceSwitchedTab() == nil, "voice stop clears it")
        // the audit file has the session id and the score, never the name
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.isEmpty ? "" : ((try? String(contentsOfFile: dir + "/" + files[0], encoding: .utf8)) ?? "")
        try expect(text.contains("\"voice:switched:s408:0.92\"") && text.contains("\"voice:switched_off\""), "audit decisions")
        try expect(!text.contains("Research") && !text.contains("notes"), "the tab's name is never written down")
    }

    // MARK: "hand it all over" (full trust, 12/28)

    static func testFullTrustGrant() throws {
        let fake = FakeLive()
        let a = Rig()
        let full = a.grantFree(callerIn(paneA), live: fake, full: true)
        try expect(full?.freeRun == true && full?.fullTrust == true, "free run + its box: full trust")
        let st = a.broker.handle(line: req("status"), caller: callerIn(paneA))
        try expect((st.result?["session"] as? [String: Any])?["full_trust"] as? Bool == true, "status says full_trust: \(st.result ?? [:])")
        let b = Rig()
        try expect(b.grantFree(callerIn(paneA), live: FakeLive(), full: false)?.fullTrust == false, "the box not ticked: no full trust")
        let c = Rig()
        let noFree = c.grantFree(callerIn(paneA), live: FakeLive(), minutes: 0, full: true)
        try expect(noFree?.freeRun == false && noFree?.fullTrust == false, "without don't-ask-each-step the box counts for nothing")
        let d = Rig()
        let noLive = d.grantFree(callerIn(paneA), live: FakeLive(), liveTicked: false, full: true)
        try expect(noLive?.fullTrust != true, "without live: no full trust")
        // the window: never ticked by "Select all", offered only with live and a free run
        let boxes = PanelBoxes(foreground: false, live: true, free: true, grant: nil, kinds: [], full: false)
        try expect(boxes.selectingAll.full == false, "Select all leaves hand-it-all-over as it is")
        try expect(boxes.fullAvailable && !PanelBoxes(foreground: false, live: true, free: false, full: false).fullAvailable
                   && !PanelBoxes(foreground: false, live: false, free: true, full: false).fullAvailable, "offered only with live + free run")
        try expect(!PanelStrings.en.fullBox.isEmpty && !PanelStrings.zhHant.fullBox.isEmpty && PanelStrings.zhHant.fullMoneyWaits.contains("%d"),
                   "the box and the step lines have their words in both languages")
        // the window does not promise more than it keeps: sending is not asked, and a payment is known only by its name or the AI's mark
        try expect(PanelResult.whenUnanswered(denyTried: true) == .deny && PanelResult.whenUnanswered(denyTried: false) == .unanswered,
                   "a Deny the click gate ignored stops the countdown")
        for t in [PanelStrings.en.fullNote, PanelStrings.zhHant.fullNote] {
            try expect((t.contains("Confirm") || t.contains("確認")) && (t.contains("misled") || t.contains("誤導"))
                       && (t.contains("terminal") || t.contains("終端機")) && (t.contains("other apps") || t.contains("清單外")),
                       "the note says what is not asked, what is not known to pay, other apps and the terminal: \(t)")
        }
    }

    static func testFullTrustSorting() throws {
        try expect(FullTrust.outcome(reasons: [], names: [nil]) == .goesOn, "asks for no named reason: a panel that goes on")
        try expect(FullTrust.outcome(reasons: [.cannotRead, .outside, .browserUnmeasured, .unread], names: [nil]) == .runs,
                   "could not read, outside the apps, a browser not measured: runs")
        try expect(FullTrust.outcome(reasons: [.sendTitle, .webSend, .mailSend, .powerTool, .paste], names: ["Send"]) == .runs, "sending, terminals, a paste: run")
        try expect(FullTrust.outcome(reasons: [.deleteTitle], names: ["Delete"]) == .goesOn, "delete: goes on")
        try expect(FullTrust.outcome(reasons: [.closeKey], names: [nil]) == .goesOn, "cmd+w: goes on")
        try expect(FullTrust.outcome(reasons: [.password], names: [nil]) == .goesOn && FullTrust.outcome(reasons: [.aiMarked], names: [nil]) == .goesOn,
                   "a password, the AI's commit: go on")
        try expect(FullTrust.outcome(reasons: [.moneyTitle], names: ["Pay now"]) == .money, "pay: money")
        try expect(FullTrust.outcome(reasons: [.sendTitle], names: ["送出訂單"]) == .money, "a name with a money word wins over send")
        try expect(FullTrust.outcome(reasons: [.moneyTitle], names: ["Place a bid"]) == .money, "a whole money word: money")
        try expect(FullTrust.outcome(reasons: [.cannotRead], names: [nil], pays: true) == .money, "the AI says it pays: money, even unread")
        try expect(FullTrust.outcome(reasons: [.moneyTitle], names: [nil]) == .money, "the money reason alone: money, whatever the names")
        try expect(FullTrust.outcome(reasons: [.mixedTitle, .moneyTitle, .deleteTitle], names: [nil]) == .money, "money with another kind: money")
        try expect(FullTrust.outcome(reasons: [.moneyTitle], names: ["立即下標"]) == .money && FullTrust.outcome(reasons: [.aiMarked], names: ["確認扣繳"]) == .money,
                   "a bid and a debit: money")
        try expect(FullTrust.paysField(["卡號"]) && FullTrust.paysField(["CVV"]) && FullTrust.paysField(["付款金額"]) && !FullTrust.paysField(["地址"]),
                   "card and payment fields")
        try expect(FullTrust.outcome(reasons: [.formEnter], names: ["Confirm"]) == .runs,
                   "the known limit: a page's plain Confirm or Enter is not known to pay (the window and the AI's guide say so)")
    }

    static func testFullTrustRuns() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        func runs(_ tool: String, _ args: [String: Any], _ label: String) throws {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "done", "\(label) runs: \(r.status) \(r.error ?? "")")
            try expect(fake.performed.count == before + 1, "\(label) posted")
        }
        fake.hit = HitInfo(role: "AXButton", title: "送出", pid: 500, bundleID: "com.google.Chrome")
        try runs("click", ["x": 400, "y": 300], "a 送出 button in Chrome")
        fake.front = RunningApp(name: "Slack", bundleID: "com.tinyspeck.slackmacgap", pid: 402, active: true)
        try runs("key", ["keys": "return"], "Enter in Slack (sends)")
        try runs("type", ["text": "hello\n"], "a line break typed in Slack")
        fake.front = RunningApp(name: "Terminal", bundleID: "com.apple.Terminal", pid: 400, active: true)
        try runs("type", ["text": "ls"], "typing in Terminal")
        try runs("key", ["keys": "return"], "Enter in Terminal")
        fake.hit = HitInfo(role: "AXButton", title: "Run", pid: 404, bundleID: "com.apple.ScriptEditor2")
        try runs("click", ["x": 400, "y": 300], "a Run button in Script Editor")
        try expect(rig.services.presented.count == 1 && rig.services.unansweredTimers.isEmpty, "no step panel, no timer (only the session window)")
        // the same steps in a plain free run still ask, and no timer is set there
        let plain = Rig()
        let f2 = FakeLive()
        plain.grantFree(callerIn(paneA), live: f2)
        f2.hit = HitInfo(role: "AXButton", title: "送出", pid: 500, bundleID: "com.google.Chrome")
        guard let seq = plain.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        let r = plain.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
        try expect(r.status == "waiting_for_person" && plain.services.unansweredTimers.isEmpty && r.result?["if_no_answer"] == nil,
                   "without full trust: asks as before, waits for the person: \(r.status) \(r.result ?? [:])")
    }

    static func testFullTrustGoesOn() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        func ask(_ tool: String, _ args: [String: Any], _ label: String) throws -> String {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            let r = rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            try expect(r.status == "waiting_for_person", "\(label) shows a panel: \(r.status) \(r.error ?? "")")
            try expect(r.result?["if_no_answer"] as? String == "goes_on" && r.result?["seconds"] as? Int == 10, "\(label): goes on in 10 s: \(r.result ?? [:])")
            try expect(fake.performed.count == before, "\(label): nothing done before the answer or the 10 seconds")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            try expect(rig.services.unansweredTimers.last.map { $0.0 == id && $0.1 == 10 } == true, "\(label): a 10-second timer for its panel")
            let m = rig.services.presented.last?.model
            try expect(m?.actionLines.contains { $0.warn && $0.text == String(format: m!.strings.fullGoesOn, 10) } == true, "\(label): the panel says it goes on")
            return id
        }
        fake.hit = HitInfo(role: "AXButton", title: "Delete", pid: 500, bundleID: "com.google.Chrome")
        var before = fake.performed.count
        var id = try ask("click", ["x": 400, "y": 300], "a Delete button")
        rig.services.results[id]?(.unanswered)
        var r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "approved" && r.result?["auto"] as? String == "no_answer" && fake.performed.count == before + 1,
                   "no answer in 10 s: it went on, and says so: \(r.status) \(r.result ?? [:])")
        // the person's deny before the 10 seconds stands; the timer after it changes nothing
        before = fake.performed.count
        id = try ask("click", ["x": 400, "y": 300], "a Delete button again")
        rig.services.results[id]?(.deny)
        rig.services.results[id]?(.unanswered)
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "denied" && fake.performed.count == before, "denied first: not done: \(r.status) \(r.error ?? "")")
        // the person's allow before the 10 seconds: done, not marked auto
        before = fake.performed.count
        id = try ask("click", ["x": 400, "y": 300], "a Delete button, allowed")
        rig.services.results[id]?(.allow(foreground: false, live: false))
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "approved" && r.result?["auto"] == nil && fake.performed.count == before + 1, "allowed by the person: done: \(r.result ?? [:])")
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        id = try ask("key", ["keys": "cmd+w"], "cmd+w")
        rig.services.results[id]?(.deny)
        fake.hit = HitInfo(role: "AXButton", title: "OK", pid: 321, bundleID: "com.apple.TextEdit")
        id = try ask("click", ["x": 400, "y": 300, "commit": true], "a step the AI marked")
        rig.services.results[id]?(.deny)
    }

    static func testFullTrustMoney() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        func ask(_ args: [String: Any], _ label: String) throws -> String {
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let r = rig.broker.handle(line: req("click", a), caller: callerIn(paneA))
            try expect(r.status == "waiting_for_person" && r.result?["if_no_answer"] as? String == "skipped", "\(label): a panel, skipped without an answer: \(r.status) \(r.result ?? [:])")
            let m = rig.services.presented.last?.model
            try expect(m?.actionLines.contains { $0.warn && $0.text == String(format: m!.strings.fullMoneyWaits, 10) } == true, "\(label): the panel says it is skipped")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            return id
        }
        fake.hit = HitInfo(role: "AXButton", title: "Pay now", pid: 500, bundleID: "com.google.Chrome")
        var before = fake.performed.count
        var id = try ask(["x": 400, "y": 300], "a Pay now button")
        rig.services.results[id]?(.unanswered)
        var r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "skipped_no_answer" && r.result?["money"] as? Bool == true && fake.performed.count == before,
                   "no answer: skipped, nothing done, the AI is told: \(r.status) \(r.error ?? "") \(r.result ?? [:])")
        before = fake.performed.count
        id = try ask(["x": 400, "y": 300], "a Pay now button, allowed")
        rig.services.results[id]?(.allow(foreground: false, live: false))
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "approved" && fake.performed.count == before + 1, "the person allows: it pays: \(r.status)")
        fake.hit = HitInfo(role: "AXButton", title: "", pid: 500, bundleID: "com.google.Chrome")
        before = fake.performed.count
        id = try ask(["x": 400, "y": 300, "pays": true], "a button without a name the AI says pays")
        rig.services.results[id]?(.unanswered)
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "skipped_no_answer" && fake.performed.count == before, "the AI's pays: skipped without an answer")
    }

    /// Enter in a payment or card field pays; Enter in another field of the page is the known limit.
    static func testFullTrustPaymentFields() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        fake.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        func enter(_ title: String, _ tool: String = "key", _ args: [String: Any] = ["keys": "return"]) throws -> Reply {
            _ = rig.lookSeq(callerIn(paneA))
            fake.focusedHit = HitInfo(role: "AXTextField", title: title, pid: 500, bundleID: "com.google.Chrome")
            return rig.broker.handle(line: req(tool, args), caller: callerIn(paneA))
        }
        for name in ["卡號", "Security code", "付款金額"] {
            let before = fake.performed.count
            var r = try enter(name)
            try expect(r.status == "waiting_for_person" && r.result?["if_no_answer"] as? String == "skipped", "Enter in \(name): a payment: \(r.status) \(r.result ?? [:])")
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            rig.services.results[id]?(.unanswered)
            r = rig.settle(callerIn(paneA), id)
            try expect(r.status == "skipped_no_answer" && fake.performed.count == before, "Enter in \(name), no answer: not done: \(r.status)")
        }
        let typed = try enter("卡號", "type", ["text": "4111\n"])
        try expect(typed.result?["if_no_answer"] as? String == "skipped", "a typed line break in a card field: a payment too")
        if let id = typed.result?["approval_id"] as? String { rig.services.results[id]?(.deny) }
        let partway = try enter("卡號", "type", ["text": "4111\n9"])
        try expect(partway.result?["if_no_answer"] as? String == "skipped", "a line break partway through the text in a card field: a payment too: \(partway.status)")
        if let id = partway.result?["approval_id"] as? String { rig.services.results[id]?(.deny) }
        for (role, name, tool, args) in [("AXIncrementor", "付款金額", "key", ["keys": "return"] as [String: Any]),
                                         ("AXComboBox", "Card number", "key", ["keys": "return"]),
                                         ("AXIncrementor", "付款金額", "type", ["text": "100\n"])] {
            _ = rig.lookSeq(callerIn(paneA))
            fake.focusedHit = HitInfo(role: role, title: name, pid: 500, bundleID: "com.google.Chrome")
            let box = rig.broker.handle(line: req(tool, args), caller: callerIn(paneA))
            try expect(box.result?["if_no_answer"] as? String == "skipped", "\(tool) Enter in a \(role) named \(name): a payment: \(box.status)")
            if let id = box.result?["approval_id"] as? String { rig.services.results[id]?(.deny) }
        }
        let other = try enter("地址")
        try expect(other.status == "done", "the known limit: Enter in another field of the page runs: \(other.status)")
        // a plain free run asks (its window says paying asks); a grant never covers it
        let plain = Rig()
        let f2 = FakeLive()
        plain.grantFree(callerIn(paneA), live: f2)
        f2.front = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        _ = plain.lookSeq(callerIn(paneA))
        f2.focusedHit = HitInfo(role: "AXTextField", title: "卡號", pid: 500, bundleID: "com.google.Chrome")
        let p = plain.broker.handle(line: req("key", ["keys": "return"]), caller: callerIn(paneA))
        try expect(p.status == "waiting_for_person" && p.result?["if_no_answer"] == nil, "a plain free run: Enter in a card field asks, no countdown: \(p.status)")
        if let id = p.result?["approval_id"] as? String { plain.services.results[id]?(.deny); _ = plain.settle(callerIn(paneA), id) }
        _ = plain.lookSeq(callerIn(paneA))
        f2.focusedHit = HitInfo(role: "AXTextField", title: "付款金額", pid: 500, bundleID: "com.google.Chrome")
        let typedPay = plain.broker.handle(line: req("type", ["text": "100\n"]), caller: callerIn(paneA))
        try expect(typedPay.status == "waiting_for_person", "a plain free run: a typed line break in a payment field asks: \(typedPay.status)")
        if let id = typedPay.result?["approval_id"] as? String { plain.services.results[id]?(.deny); _ = plain.settle(callerIn(paneA), id) }
        _ = plain.lookSeq(callerIn(paneA))
        f2.focusedHit = HitInfo(role: "AXTextField", title: "卡號", pid: 500, bundleID: "com.google.Chrome")
        let plainPartway = plain.broker.handle(line: req("type", ["text": "4111\n9"]), caller: callerIn(paneA))
        try expect(plainPartway.status == "waiting_for_person", "a plain free run: a line break partway through the text in a card field asks: \(plainPartway.status)")
        if let id = plainPartway.result?["approval_id"] as? String { plain.services.results[id]?(.deny); _ = plain.settle(callerIn(paneA), id) }
        _ = plain.lookSeq(callerIn(paneA))
        f2.focusedHit = HitInfo(role: "AXComboBox", title: "卡號", pid: 500, bundleID: "com.google.Chrome")
        let suggest = plain.broker.handle(line: req("key", ["keys": "return"]), caller: callerIn(paneA))
        try expect(suggest.status == "waiting_for_person", "a plain free run: Enter in a card field with suggestions asks: \(suggest.status)")
        if let id = suggest.result?["approval_id"] as? String { plain.services.results[id]?(.deny); _ = plain.settle(callerIn(paneA), id) }
        _ = plain.lookSeq(callerIn(paneA))
        f2.focusedHit = HitInfo(role: "AXTextField", title: "地址", pid: 500, bundleID: "com.google.Chrome")
        let addr = plain.broker.handle(line: req("key", ["keys": "return"]), caller: callerIn(paneA))
        try expect(addr.status == "done", "a plain free run: Enter in another field runs as before: \(addr.status)")
    }

    /// Going on by itself, nobody said yes: what was checked when it was asked is checked again.
    static func testFullTrustGoesOnChecksAgain() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        let chrome = RunningApp(name: "Google Chrome", bundleID: "com.google.Chrome", pid: 500, active: true)
        func cmdW() throws -> String {
            fake.front = chrome
            _ = rig.lookSeq(callerIn(paneA))
            let r = rig.broker.handle(line: req("key", ["keys": "cmd+w"]), caller: callerIn(paneA))
            guard r.result?["if_no_answer"] as? String == "goes_on", let id = r.result?["approval_id"] as? String else {
                throw TestFailure(message: "cmd+w should go on: \(r.status) \(r.result ?? [:])")
            }
            return id
        }
        var before = fake.performed.count
        var id = try cmdW()
        fake.front = RunningApp(name: "Terminal", bundleID: "com.apple.Terminal", pid: 77, active: true)
        rig.services.results[id]?(.unanswered)
        var r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "screen_changed" && fake.performed.count == before, "another app came forward: not sent there: \(r.status)")
        try expect((r.error ?? "").hasPrefix("Nobody answered") && !(r.error ?? "").contains("person allowed"),
                   "the AI is not told the person allowed it: \(r.error ?? "")")
        before = fake.performed.count
        id = try cmdW()
        fake.input = 0.2
        fake.ownPost = 30
        rig.services.results[id]?(.unanswered)
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "person_active" && fake.performed.count == before, "the person is typing: it waits for them: \(r.status)")
        fake.input = 100
        before = fake.performed.count
        id = try cmdW()
        rig.services.results[id]?(.unanswered)
        r = rig.settle(callerIn(paneA), id)
        try expect(r.status == "approved" && fake.performed.count == before + 1, "same app, nobody typing: it goes on: \(r.status)")
    }

    static func testFullTrustFinance() throws {
        let rig = Rig()
        let fake = FakeLive()
        rig.grantFree(callerIn(paneA), live: fake, full: true)
        guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
        fake.hit = HitInfo(role: "AXButton", title: "Chart", pid: 700, bundleID: "com.apple.stocks")
        let before = fake.performed.count
        let r = rig.broker.handle(line: req("click", ["x": 400, "y": 300, "seq": seq]), caller: callerIn(paneA))
        try expect(r.status == "blocked_app" && fake.performed.count == before, "a finance app is not touched: \(r.status) \(r.error ?? "")")
    }
}
