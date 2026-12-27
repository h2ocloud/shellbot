import AppKit
import CoreGraphics
import Foundation

// Self-test of Grant.swift and GrantPanel.swift: "hand it over".

private let mail = "com.apple.mail"
private let chrome = "com.google.Chrome"
private let site = "intranet.example.com"
private let binding1 = CallerBinding(peerPid: 999, peerStart: 51_000, aiPid: 950, aiStart: 50_000)

/// A caller of paneA as the helper's lookup gives it, with the programs it found (the grant is given to these).
private func bound(_ pane: PaneIdentity? = paneA, _ b: CallerBinding? = binding1, ai: AIKind = .claude) -> CallerInfo {
    var c = callerIn(pane, ai: ai)
    c.binding = b
    return c
}

extension SelfTest {
    static let grantTests: [(String, () throws -> Void)] = [
        ("test_grant_reasons_say_no_exactly_where_the_free_run_rule_says_no", testReasonsAgree),
        ("test_grant_kinds_money_words_win_two_kinds_ask_permanent_and_odd_keys_never", testKinds),
        ("test_grant_internal_sites_full_hosts_https_only_no_tricks_frames_and_excluded_paths", testSites),
        ("test_grant_is_made_only_by_the_window_and_starts_later_requests_of_the_same_programs_only", testMadeAndMatched),
        ("test_grant_window_offers_it_only_for_a_verified_live_request_with_named_ordinary_apps", testOffered),
        ("test_grant_session_is_refused_to_another_program_in_the_same_tab", testOtherProgram),
        ("test_grant_covers_only_ticked_kinds_never_the_ai_flag_money_or_unread_steps", testCoversKinds),
        ("test_grant_in_a_browser_only_on_a_listed_site_read_twice_and_enter_in_a_form_is_send", testBrowserSites),
        ("test_grant_ends_with_stop_lock_and_time_and_its_sessions_end_with_it", testEnds),
        ("test_grant_summary_counts_each_kind_per_app_and_stays_open", testSummary),
        ("test_grant_select_all_ticks_the_grant_and_its_three_kinds_not_the_sites", testSelectAll),
        ("test_grant_window_shows_the_internal_sites_box_only_when_there_is_a_list", testSitesBoxShown),
        ("test_money_access_and_account_words_ask_with_every_kind_ticked_in_every_app_and_role", testSecondRoundWords),
        ("test_a_grant_stays_on_screen_keeps_the_helper_and_ends_with_its_ai_program_leaving_a_summary", testGrantLife),
        ("test_a_grant_left_running_by_a_helper_that_ended_comes_back_as_a_summary_and_never_as_a_grant", testGrantJournal),
        ("test_site_paths_with_semicolons_or_backslashes_never_count_and_exclusions_are_prefixes", testSitePaths),
        ("test_a_screen_plugged_in_gets_the_badge_and_the_banner_with_what_they_said_and_a_hidden_one_stays_hidden", testScreensChange),
        ("test_while_a_grant_runs_typed_text_that_goes_on_after_a_line_break_asks_and_no_kind_covers_it", testTextAfterBreak),
        ("test_while_a_grant_runs_delete_in_a_mail_list_is_a_delete_and_the_access_words_are_never_handed_over", testDeleteKeyAndAccessWords),
        ("test_a_background_step_window_names_the_window_and_in_a_browser_the_site", testBackgroundWindowAndSite),
        ("test_a_delete_only_background_grant_closes_a_window_by_its_close_button_without_asking", testDeleteGrantClosesInBackground),
        ("test_background_only_when_asked_and_ticked_reads_a_named_apps_own_window_without_a_picture", testBackgroundMade),
        ("test_background_steps_by_element_only_re_read_no_pointer_and_stop_when_the_app_comes_forward", testBackgroundSteps),
        ("test_a_full_trust_grant_starts_full_trust_sessions_that_keep_every_limit", testFullTrustGrantSessions),
    ]

    // MARK: the rules

    static func testReasonsAgree() throws {
        let titles: [String?] = [nil, "", "Send", "Submit", "Delete", "Remove", "Pay now", "下單", "訂閱", "Subscribe", "送出訂單", "Close",
                                 "Close Window", "Quit", "Log Out", "Move to Trash", "Empty Trash", "Delete account", "永久刪除", "清空垃圾桶",
                                 "Publish", "Authorize", "Allow", "Invite", "Make public", "Generate token", "Inspect", "Paste", "Next",
                                 "OK", "Continue", "Clear History", "Send and Delete", "Permanently", "傳送", "刪除", "關閉", "發布"]
        let roles = ["AXButton", "AXMenuItem", "AXLink", "AXStaticText"]
        let keys: [String?] = [nil, "enter", "cmd+enter", "shift+enter", "cmd+delete", "cmd+shift+delete", "cmd+option+delete", "cmd+w",
                               "cmd+shift+w", "cmd+q", "cmd+shift+q", "cmd+shift+d", "cmd+v", "f12", "cmd+option+i", "tab", "e", "ctrl+enter"]
        let categories: [Category] = [.general, .communication, .browser, .fileManager, .powerTool]
        var checked = 0
        for c in categories { for role in roles { for t in titles { for k in keys {
            let reasons = LiveRules.askReasons(category: c, role: role, title: t, keys: k)
            let asks = LiveRules.stillAsksWhenFree(category: c, role: role, title: t, keys: k, commit: false)
            try expect(reasons.isEmpty == !asks, "\(c) \(role) \(t ?? "nil") \(k ?? "nil"): reasons \(reasons), free run asks \(asks)")
            // the whole step, menu items included: the free tier is L3 exactly when the step has a reason
            let hit = HitInfo(role: role, title: t ?? "", pid: 1, bundleID: "x.y")
            for action in [Action.element, .coordinate] {
                let tier = LiveRules.tier(action: action, category: c, hit: hit, keys: k, commit: false, verified: true, free: true)
                let step = LiveRules.stepReasons(category: c, hit: hit, keys: k, dropCategory: nil, dropHit: nil, verified: true)
                try expect(step.isEmpty == (tier != .L3), "\(c) \(role) \(t ?? "nil") \(k ?? "nil") \(action): step reasons \(step), tier \(tier)")
            }
            checked += 1
        } } } }
        try expect(checked > 10_000, "the grid is wide: \(checked)")
    }

    static func testKinds() throws {
        let all = Set(GrantKind.allCases)
        func reasons(_ title: String?, _ role: String = "AXButton", _ keys: String? = nil, _ c: Category = .communication) -> Set<AskReason> {
            LiveRules.stepReasons(category: c, hit: HitInfo(role: role, title: title ?? "", pid: 1, bundleID: mail), keys: keys,
                                  dropCategory: nil, dropHit: nil, verified: true)
        }
        func kinds(_ r: Set<AskReason>) -> Set<GrantKind>? { r.allSatisfy { $0.needs != nil } ? GrantRules.kinds(r) : nil }
        let named: [(String, Set<GrantKind>)] = [("Send", [.send]), ("Submit", [.send]), ("傳送", [.send]), ("Delete", [.delete]),
                                                 ("Remove", [.delete]), ("刪除", [.delete]), ("Publish", [.publish]), ("發布", [.publish]), ("Merge", [.publish]), ("Deploy", [.publish])]
        for (title, want) in named {
            try expect(kinds(reasons(title)) == want, "\(title) is \(want): \(reasons(title))")
        }
        for (title, role) in [("Close", "AXButton"), ("Move to Trash", "AXMenuItem"), ("Close Window", "AXMenuItem"), ("關閉", "AXButton")] {
            try expect(kinds(reasons(title, role)) == [.delete], "\(title) is a delete: \(reasons(title, role))")
        }
        // never covered, Select all included
        for title in ["送出訂單", "下單", "立即訂購", "訂閱", "Subscribe", "Order now", "Donate", "匯款", "儲值", "付款", "結帳", "Pay", "Buy",
                      "Checkout", "Transfer", "Send and Delete", "Delete account", "永久刪除", "Delete permanently", "Empty Trash", "清空垃圾桶",
                      "Quit", "Log Out", "Clear History", "Reset", "Authorize", "Allow", "Approve", "Revoke", "Generate token", "新增權杖",
                      "Erase"] {
            let r = reasons(title, title == "Empty Trash" || title == "Quit" || title == "Log Out" ? "AXMenuItem" : "AXButton")
            try expect(!r.isEmpty && kinds(r) == nil, "\(title) is never handed over: \(r)")
            try expect(!GrantRules.lets(r, kinds: all, inBrowser: false, siteListed: true), "\(title) asks with every kind ticked")
        }
        try expect(kinds(reasons("Inspect", "AXMenuItem", nil, .browser)) == nil && kinds(reasons(nil, "AXWebArea", "f12", .browser)) == nil
                   && kinds(reasons(nil, "AXTextField", "cmd+v", .browser)) == nil, "developer tools and a paste in a browser: never")
        try expect(reasons("送出訂單").contains(.moneyTitle) && reasons("送出訂單").contains(.sendTitle), "送出訂單 pays, whatever else it says")
        try expect(reasons("Send and Publish").contains(.mixedTitle), "a name with two kinds asks")
        // keys: only the plain ones
        let plainKeys: [(String, Set<GrantKind>)] = [("cmd+enter", [.send]), ("enter", [.send]), ("cmd+delete", [.delete]), ("cmd+w", [.delete]), ("cmd+q", [.delete])]
        for (k, want) in plainKeys {
            try expect(kinds(reasons(nil, "AXTextArea", k)) == want, "\(k) is \(want): \(reasons(nil, "AXTextArea", k))")
        }
        for k in ["cmd+option+delete", "cmd+shift+delete", "cmd+shift+q", "cmd+option+q", "cmd+shift+w", "cmd+ctrl+delete", "ctrl+enter", "cmd+option+enter"] {
            let r = reasons(nil, "AXTextArea", k)
            try expect(!r.isEmpty && kinds(r) == nil, "\(k) is never handed over: \(r)")
        }
        try expect(kinds(reasons(nil, "AXTextArea", "cmd+shift+d")) == [.send], "Mail's send key is a send")
        // what BrokerLive reads: only the close button, the Trash, a send in a page and a form's Enter are kinds
        let coverable: Set<AskReason> = [.sendTitle, .sendKey, .mailSend, .webSend, .formEnter, .deleteTitle, .closeTitle, .deleteKey, .closeKey,
                                         .quitKey, .closeButton, .trashDrop, .publishTitle, .sharesTitle]
        for r in [AskReason.powerTool, .moneyTitle, .mixedTitle, .closingOther, .permanent, .grantTitle, .makesKey, .devTools, .paste, .otherKey,
                  .aiMarked, .unverified, .unread, .password, .scriptURL, .secret, .consent, .outside, .browserUnmeasured, .cannotRead,
                  .textAfterBreak] {
            try expect(!r.covered(by: all) && !coverable.contains(r), "\(r) is never covered")
        }
        for r in coverable { try expect(r.covered(by: all), "\(r) can be covered") }
        try expect(!GrantRules.lets([], kinds: all, inBrowser: false, siteListed: true), "no reason: nothing to cover (the step did not ask)")
        try expect(!GrantRules.lets([.sendTitle], kinds: [.delete, .publish], inBrowser: false, siteListed: true), "an unticked kind asks")
        try expect(GrantRules.lets([.sendTitle, .closeButton], kinds: [.send, .delete], inBrowser: false, siteListed: false), "both ticked: runs")
        try expect(!GrantRules.lets([.sendTitle], kinds: all, inBrowser: true, siteListed: false), "in a browser off the list: asks")
    }

    static func testSites() throws {
        let text = """
        # internal sites
        \(site)
        https://wiki.example.com/
        files.example.com !/static/webtools/ !/upload/
        *.example.com
        http://plain.example.com
        port.example.com:8443
        path.example.com/app
        user@who.example.com
        localhost
        \(site)
        """
        let (sites, ignored) = GrantRules.parseSites(text)
        try expect(sites.map { $0.host } == [site, "wiki.example.com", "files.example.com"], "hosts: \(sites.map { $0.host })")
        try expect(sites[2].excluded == ["/static/webtools/", "/upload/"], "excluded paths: \(sites[2].excluded)")
        try expect(ignored.count == 7, "wildcards, other schemes, ports, paths, users, bare names and repeats are ignored: \(ignored)")
        func listed(_ pages: [String]?) -> Bool { GrantRules.siteListed(pages, sites: sites) }
        for ok in ["https://\(site)/form", "https://\(site)", "https://\(site):443/x", "https://INTRANET.example.com./x?q=1",
                   "https://files.example.com/docs/a", "https://files.example.com/static/webtoolsx/"] {
            try expect(listed([ok]), "\(ok) is listed")
        }
        for no in ["http://\(site)/form", "https://\(site).evil.test/", "https://evil.test/?next=\(site)", "https://evil.test/\(site)/",
                   "https://\(site)@evil.test/", "https://me@\(site)/", "https://\(site):8443/", "https://sub.\(site)/", "about:blank",
                   "blob:https://\(site)/0b1c", "data:text/html,<b>\(site)</b>", "", "javascript:alert(1)",
                   "https://files.example.com/static/webtools/page.html", "https://files.example.com/Static/WebTools/x",
                   "https://files.example.com/static//webtools/x", "https://files.example.com/static/%77ebtools/x",
                   "https://files.example.com/a/../static/webtools/x", "https://files.example.com/static/%2e/webtools/x",
                   "https://files.example.com/upload"] {
            try expect(!listed([no]), "\(no) is not listed")
        }
        try expect(!listed(nil) && !listed([]), "nothing read: not listed")
        try expect(!listed(["https://\(site)/frame", "https://evil.test/"]), "a listed frame inside a page that is not: not listed")
        try expect(!listed(["https://evil.test/frame", "https://\(site)/"]), "a frame of another site inside a listed page: not listed")
        try expect(listed(["https://\(site)/frame", "https://wiki.example.com/"]), "every page around it listed: listed")
        try expect(!GrantRules.siteListed(["https://\(site)/"], sites: []), "an empty list lists nothing")
    }

    // MARK: making and matching

    /// A live free-run request with the window answered: `grant` is what the hand-over part says.
    private static func ask(_ rig: Rig, _ caller: CallerInfo, apps: [String] = [mail], grant: GrantChoice?, live fake: FakeLive? = nil,
                            minutes: Int = 30, full: Bool = false) -> (Reply, PanelModel?) {
        if let f = fake { rig.broker.live = f }
        let r = rig.broker.handle(line: req("session_request", ["apps": apps, "reason": "test", "live": true]), caller: caller)
        guard r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String else { return (r, nil) }
        let model = rig.services.presented.last?.model
        rig.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: minutes, grant: grant, fullTrust: full))
        return (r, model)
    }

    /// A grant made in a window with "hand it all over" ticked: the sessions it starts without a window have full trust, and
    /// keep every limit of it (finance apps refused, a payment skipped without an answer, a delete on a 10-second timer).
    static func testFullTrustGrantSessions() throws {
        let rig = Rig()
        let fake = FakeLive()
        let chrome = "com.google.Chrome"
        let (first, _) = ask(rig, bound(), apps: [chrome], grant: GrantChoice(hours: 2, kinds: [.send], sites: false), live: fake, full: true)
        try expect(first.status == "waiting_for_person" && rig.policy.grant(for: paneA)?.fullTrust == true, "the window's grant carries full trust")
        rig.clock.t += 600
        let again = rig.broker.handle(line: req("session_request", ["apps": [chrome], "reason": "next", "live": true]), caller: bound())
        let s = rig.policy.session(for: paneA)
        try expect(again.status == "approved" && s?.byGrant == true && s?.freeRun == true && s?.fullTrust == true,
                   "a session of the grant, without a window, has full trust: \(again.status)")
        func click(_ hit: HitInfo, _ extra: [String: Any] = [:]) throws -> Reply {
            guard let seq = rig.lookSeq(bound()) else { throw TestFailure(message: "no seq") }
            fake.hit = hit
            var a: [String: Any] = ["x": 400, "y": 300, "seq": seq]
            a.merge(extra) { $1 }
            return rig.broker.handle(line: req("click", a), caller: bound())
        }
        var before = fake.performed.count
        var r = try click(HitInfo(role: "AXButton", title: "Chart", pid: 700, bundleID: "com.apple.stocks"))
        try expect(r.status == "blocked_app" && fake.performed.count == before, "a finance app: refused: \(r.status)")
        before = fake.performed.count
        r = try click(HitInfo(role: "AXButton", title: "Pay now", pid: 500, bundleID: chrome))
        try expect(r.status == "waiting_for_person" && r.result?["if_no_answer"] as? String == "skipped", "a payment waits: \(r.result ?? [:])")
        guard let pay = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
        rig.services.results[pay]?(.unanswered)
        r = rig.settle(bound(), pay)
        try expect(r.status == "skipped_no_answer" && fake.performed.count == before, "no answer: the payment is skipped: \(r.status)")
        r = try click(HitInfo(role: "AXButton", title: "Delete", pid: 500, bundleID: chrome))
        try expect(r.status == "waiting_for_person" && r.result?["if_no_answer"] as? String == "goes_on"
                   && rig.services.unansweredTimers.last?.0 == r.result?["approval_id"] as? String, "a delete: a panel on a 10-second timer")
        if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.deny) }
        // full trust and a grant that covers sending on a listed site: Enter in a form field runs under the grant, but Enter
        // in a card field (or a line break partway through what is typed there) is a payment no grant covers
        let rig3 = Rig()
        rig3.services.sitesText = "\(site)\n"
        let f3 = FakeLive()
        f3.front = RunningApp(name: "Google Chrome", bundleID: chrome, pid: 505, active: true)
        _ = ask(rig3, bound(), apps: [chrome], grant: GrantChoice(hours: 2, kinds: [.send], sites: true), live: f3, full: true)
        try expect(rig3.policy.session(for: paneA)?.fullTrust == true, "full trust with a listed-site grant")
        f3.pages = ["https://\(site)/form"]
        f3.focusedHit = HitInfo(role: "AXTextField", title: "Name", pid: 505, bundleID: chrome)
        try runs(try step(rig3, bound(), f3, "key", ["keys": "enter"]), f3, "full trust: Enter in a form field on a listed site, send granted", kinds: ["send"])
        f3.focusedHit = HitInfo(role: "AXTextField", title: "Card number", pid: 505, bundleID: chrome)
        for (tool, args) in [("key", ["keys": "enter"] as [String: Any]), ("type", ["text": "4111\n9"])] {
            let (p, before) = try step(rig3, bound(), f3, tool, args)
            try expect(p.status == "waiting_for_person" && p.result?["if_no_answer"] as? String == "skipped",
                       "full trust, send granted, listed site: \(tool) in a card field waits as a payment: \(p.status) \(p.result ?? [:])")
            guard let id = p.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            rig3.services.results[id]?(.unanswered)
            let done = rig3.settle(bound(), id)
            try expect(done.status == "skipped_no_answer" && f3.performed.count == before, "no answer: skipped, nothing done: \(done.status)")
        }
        // a grant made without the box gives none
        let rig2 = Rig()
        _ = ask(rig2, bound(), apps: [chrome], grant: GrantChoice(hours: 2, kinds: [.send], sites: false), live: FakeLive())
        rig2.clock.t += 600
        _ = rig2.broker.handle(line: req("session_request", ["apps": [chrome], "reason": "next", "live": true]), caller: bound())
        try expect(rig2.policy.grant(for: paneA)?.fullTrust == false && rig2.policy.session(for: paneA)?.fullTrust == false,
                   "without the box: neither the grant nor its sessions")
    }

    static func testMadeAndMatched() throws {
        let rig = Rig()
        let fake = FakeLive()
        let (first, model) = ask(rig, bound(), apps: [mail, "com.apple.Notes"], grant: GrantChoice(hours: 2, kinds: [.send], sites: false), live: fake)
        try expect(first.status == "waiting_for_person" && model?.grantOffered == true, "the first request asks in the window, which offers it")
        guard let g = rig.policy.grant(for: paneA), let s = rig.policy.session(for: paneA) else { throw TestFailure(message: "no grant") }
        try expect(s.grantId == g.id && !s.byGrant && g.kinds == [.send] && g.binding == binding1 && g.endsAt - g.createdAt == 7200,
                   "the window's session is covered by the grant, for 2 hours, for these programs")
        // the rule itself: the same pane and programs in another tmux session (a restarted server reusing the pane's ids) is not it
        try expect(GrantRules.covers(g, pane: paneA, tmuxSession: g.tmuxSession, ai: .claude, verified: true, binding: binding1, live: true,
                                     apps: [mail], at: rig.clock.t), "the grant's own tmux session matches")
        try expect(!GrantRules.covers(g, pane: paneA, tmuxSession: (g.tmuxSession ?? "") + "-other", ai: .claude, verified: true, binding: binding1,
                                      live: true, apps: [mail], at: rig.clock.t), "another tmux session does not")
        let shown = rig.services.presented.count
        // the same programs, apps within the grant: no window
        rig.clock.t += 600
        let again = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "next", "live": true]), caller: bound())
        try expect(again.status == "approved" && rig.services.presented.count == shown, "a later request starts without the window: \(again.status)")
        let s2 = rig.policy.session(for: paneA)
        try expect(s2?.byGrant == true && s2?.freeRun == true && s2?.grantId == g.id && s2?.apps == [mail], "a session of the grant, free run")
        try expect((again.result?["grant"] as? [String: Any])?["kinds"] as? [String] == ["send"], "the reply says what the grant covers")
        // anything else asks in the window again
        let others: [(CallerInfo, [String], Bool, String)] = [
            (bound(), [mail, "com.apple.Safari"], true, "an app outside the grant"),
            (bound(paneA, CallerBinding(peerPid: 1234, peerStart: 51_000, aiPid: 950, aiStart: 50_000)), [mail], true, "another connecting program in the same tab"),
            (bound(paneA, CallerBinding(peerPid: 999, peerStart: 99_999, aiPid: 950, aiStart: 50_000)), [mail], true, "the same pid started again"),
            (bound(paneA, CallerBinding(peerPid: 999, peerStart: 51_000, aiPid: 951, aiStart: 50_000)), [mail], true, "another AI program"),
            (bound(paneA, nil), [mail], true, "programs the helper could not tell"),
            (bound(paneB), [mail], true, "another tab"),
            (bound(), [mail], false, "a request that is not live"),
        ]
        for (caller, apps, live, label) in others {
            let r = rig.broker.handle(line: req("session_request", ["apps": apps, "reason": "x", "live": live]), caller: caller)
            try expect(r.status == "waiting_for_person", "\(label) asks in the window: \(r.status)")
            if let id = r.result?["approval_id"] as? String { rig.services.results[id]?(.allow(foreground: false)) }
            try expect(rig.policy.grant(for: paneA)?.id == g.id, "\(label): the grant itself stays")
        }
        let outside = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: .notInTab(peerPid: 999))
        try expect(outside.status == "not_in_tab", "outside a tab: refused as ever")
        // a grant is never made without the window's box, or from a window that did not offer it
        let rig2 = Rig()
        _ = ask(rig2, bound(), grant: nil, live: FakeLive())
        try expect(rig2.policy.grant(for: paneA) == nil, "Allow without the box: no grant")
        _ = ask(rig2, bound(paneB, nil), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: FakeLive())
        try expect(rig2.policy.grant(for: paneB) == nil, "a window that did not offer it: no grant, whatever comes back")
        let rig3 = Rig()
        _ = ask(rig3, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: FakeLive(), minutes: 0)
        try expect(rig3.policy.grant(for: paneA) == nil, "without \"don't ask each step\": no grant")
        _ = ask(rig3, bound(), grant: GrantChoice(hours: 3, kinds: [.send], sites: false), live: FakeLive())
        try expect(rig3.policy.grant(for: paneA) == nil, "a length the window does not offer: no grant")
    }

    static func testOffered() throws {
        let rig = Rig()
        rig.broker.live = FakeLive()
        func offered(_ caller: CallerInfo, _ apps: [String], live: Bool = true) -> Bool? {
            let before = rig.services.presented.count
            let r = rig.broker.handle(line: req("session_request", ["apps": apps, "reason": "x", "live": live]), caller: caller)
            guard rig.services.presented.count == before + 1, let id = r.result?["approval_id"] as? String else { return nil }
            let m = rig.services.presented.last?.model
            rig.services.results[id]?(.deny)
            rig.clock.t += rig.policy.limits.lockoutSeconds + rig.policy.limits.cooldownAfterDeny + 1
            return m?.grantOffered
        }
        try expect(offered(bound(), [mail]) == true, "a verified AI, live, named ordinary apps: offered")
        try expect(offered(bound(paneA, binding1, ai: .pi), [mail]) == false, "an AI that cannot be verified: not offered")
        try expect(offered(bound(), []) == false, "the whole computer: not offered")
        try expect(offered(bound(), [mail], live: false) == false, "not live: not offered")
        try expect(offered(bound(), [mail, "com.apple.Terminal"]) == false, "with a terminal: not offered")
        try expect(offered(bound(), [mail, "com.apple.stocks"]) == false, "with a finance app: not offered")
        try expect(offered(bound(paneA, nil), [mail]) == false, "programs the helper could not tell: not offered")
        rig.services.sitesText = "\(site)\n*.example.com\n"
        _ = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: bound())
        let m = rig.services.presented.last?.model
        try expect(m?.grantSites.map { $0.host } == [site] && m?.grantSitesIgnored == 1, "the window lists the sites of the file, one line ignored")
    }

    private static func step(_ rig: Rig, _ caller: CallerInfo, _ fake: FakeLive, _ tool: String, _ args: [String: Any]) throws -> (Reply, Int) {
        guard let seq = rig.lookSeq(caller) else { throw TestFailure(message: "no seq") }
        var a = args; a["seq"] = seq
        let before = fake.performed.count
        return (rig.broker.handle(line: req(tool, a), caller: caller), before)
    }

    private static func asks(_ rig: Rig, _ caller: CallerInfo, _ fake: FakeLive, _ r: (Reply, Int), _ label: String) throws {
        guard r.0.status == "waiting_for_person", let id = r.0.result?["approval_id"] as? String else {
            throw TestFailure(message: "\(label) did not ask: \(r.0.status) \(r.0.error ?? "")")
        }
        try expect(fake.performed.count == r.1, "\(label): nothing done before the answer")
        rig.services.results[id]?(.deny)
        _ = rig.settle(caller, id)
    }

    private static func runs(_ r: (Reply, Int), _ fake: FakeLive, _ label: String, kinds: [String]) throws {
        try expect(r.0.status == "done" && fake.performed.count == r.1 + 1, "\(label) runs: \(r.0.status) \(r.0.error ?? "")")
        try expect(r.0.result?["granted"] as? [String] == kinds, "\(label): the reply names the kinds \(String(describing: r.0.result?["granted"]))")
    }

    static func testOtherProgram() throws {
        let rig = Rig()
        let fake = FakeLive()
        _ = ask(rig, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: fake)
        let r = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: bound())
        try expect(r.status == "approved", "a session of the grant: \(r.status)")
        let script = bound(paneA, CallerBinding(peerPid: 4242, peerStart: 70_000, aiPid: 950, aiStart: 50_000))
        for tool in ["look", "click"] {
            let s = rig.broker.handle(line: req(tool, ["x": 10, "y": 10, "seq": 1]), caller: script)
            try expect(s.status == "grant_other_program", "a script of the same AI in the same tab cannot \(tool) in it: \(s.status)")
        }
        try expect(rig.lookSeq(bound()) != nil, "the program it was given to can")
        // the session the window itself opened stays the tab's, as before: another program there gets no kinds covered
        let rig2 = Rig()
        let f2 = FakeLive()
        f2.front = RunningApp(name: "Mail", bundleID: mail, pid: 600, active: true)
        _ = ask(rig2, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: f2)
        f2.hit = HitInfo(role: "AXButton", title: "Send", pid: 600, bundleID: mail)
        try asks(rig2, script, f2, try step(rig2, script, f2, "click", ["x": 400, "y": 300]), "Send from another program in the window's session")
        try runs(try step(rig2, bound(), f2, "click", ["x": 400, "y": 300]), f2, "Send from the program the grant was given to", kinds: ["send"])
    }

    static func testCoversKinds() throws {
        let rig = Rig()
        let fake = FakeLive()
        fake.front = RunningApp(name: "Mail", bundleID: mail, pid: 600, active: true)
        _ = ask(rig, bound(), apps: [mail, "com.apple.finder"], grant: GrantChoice(hours: 1, kinds: [.send, .delete], sites: false), live: fake)
        let c = bound()
        func button(_ title: String, _ id: String = mail, role: String = "AXButton") { fake.hit = HitInfo(role: role, title: title, pid: 600, bundleID: id) }
        button("Send")
        try runs(try step(rig, c, fake, "click", ["x": 400, "y": 300]), fake, "Send in Mail", kinds: ["send"])
        button("Delete")
        try runs(try step(rig, c, fake, "click", ["x": 400, "y": 300]), fake, "Delete in Mail", kinds: ["delete"])
        button("Next")
        let plain = try step(rig, c, fake, "click", ["x": 400, "y": 300])
        try expect(plain.0.status == "done" && plain.0.result?["granted"] == nil, "a step nothing asks for runs as in any free run")
        for (title, label) in [("Publish", "an unticked kind"), ("Pay now", "pay"), ("送出訂單", "an order"), ("Subscribe", "a subscription"),
                               ("Send and Publish", "two kinds"), ("Delete account", "a permanent delete"), ("Authorize", "giving access")] {
            button(title)
            try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "\(label) (\(title))")
        }
        button("Next")
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300, "commit": true]), "a step the AI marked important")
        button("Send")
        fake.hit?.unread = true
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "a Send that could not be read")
        button("Send", "com.apple.Notes")
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "a Send in an app the session did not name")
        // keys: plain ones only
        fake.focusedHit = HitInfo(role: "AXTextArea", title: "Message", pid: 600, bundleID: mail)
        try runs(try step(rig, c, fake, "key", ["keys": "cmd+enter"]), fake, "cmd+Enter in Mail", kinds: ["send"])
        fake.front = RunningApp(name: "Finder", bundleID: "com.apple.finder", pid: 601, active: true)
        fake.focusedHit = HitInfo(role: "AXRow", title: "report.txt", pid: 601, bundleID: "com.apple.finder")
        try runs(try step(rig, c, fake, "key", ["keys": "cmd+delete"]), fake, "cmd+delete in Finder", kinds: ["delete"])
        try asks(rig, c, fake, try step(rig, c, fake, "key", ["keys": "cmd+option+delete"]), "cmd+option+delete (deletes at once)")
        try asks(rig, c, fake, try step(rig, c, fake, "key", ["keys": "cmd+shift+delete"]), "cmd+shift+delete (empties the Trash)")
    }

    static func testBrowserSites() throws {
        func rigWith(_ choice: GrantChoice, sites: String?) throws -> (Rig, FakeLive) {
            let rig = Rig()
            rig.services.sitesText = sites
            let fake = FakeLive()
            fake.front = RunningApp(name: "Google Chrome", bundleID: chrome, pid: 505, active: true)
            _ = ask(rig, bound(), apps: [chrome], grant: choice, live: fake)
            guard rig.policy.grant(for: paneA) != nil else { throw TestFailure(message: "no grant") }
            fake.hit = HitInfo(role: "AXButton", title: "Submit", pid: 505, bundleID: chrome)
            return (rig, fake)
        }
        let c = bound()
        let all = Set(GrantKind.allCases)
        // no list, or the box not ticked: a send in a browser asks on every site
        let (r0, f0) = try rigWith(GrantChoice(hours: 1, kinds: all, sites: false), sites: "\(site)\n")
        f0.pages = ["https://\(site)/form"]
        try asks(r0, c, f0, try step(r0, c, f0, "click", ["x": 400, "y": 300]), "Submit with the sites box unticked")
        let (r1, f1) = try rigWith(GrantChoice(hours: 1, kinds: all, sites: true), sites: nil)
        f1.pages = ["https://\(site)/form"]
        try asks(r1, c, f1, try step(r1, c, f1, "click", ["x": 400, "y": 300]), "Submit with no list on this Mac")
        // the list ticked: only on a listed site, read before and again just before the step
        let (rig, fake) = try rigWith(GrantChoice(hours: 1, kinds: all, sites: true), sites: "\(site)\n")
        fake.pages = ["https://\(site)/form"]
        try runs(try step(rig, c, fake, "click", ["x": 400, "y": 300]), fake, "Submit on a listed site", kinds: ["send"])
        try expect(fake.pageReads.count == 2, "the address was read before and again just before the step: \(fake.pageReads.count)")
        for (pages, label) in [(["https://other.example.org/form"], "another site"), (nil, "an address that cannot be read"),
                               (["about:blank"], "about:blank"), (["https://\(site)/frame", "https://evil.test/"], "a listed frame in another site")] {
            fake.pages = pages
            fake.pageReads = []
            try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "Submit on \(label)")
        }
        fake.pages = ["https://\(site)/form"]
        fake.pagesNext = .some(["https://other.example.org/"])
        fake.pageReads = []
        let (moved, before) = try step(rig, c, fake, "click", ["x": 400, "y": 300])
        try expect(moved.status == "screen_changed" && fake.performed.count == before, "the page changed before the step: nothing done (\(moved.status))")
        fake.pagesNext = nil
        fake.hit = HitInfo(role: "AXButton", title: "送出訂單", pid: 505, bundleID: chrome)
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "an order on a listed site")
        // the list in the file changes after Allow: the grant keeps the list it was given
        rig.services.sitesText = "other.example.org\n"
        fake.hit = HitInfo(role: "AXButton", title: "Submit", pid: 505, bundleID: chrome)
        fake.pages = ["https://other.example.org/form"]
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "Submit on a site added to the file later")
        // Enter in a page's form field: a send under the grant
        fake.pages = ["https://\(site)/form"]
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Name", pid: 505, bundleID: chrome)
        try runs(try step(rig, c, fake, "key", ["keys": "enter"]), fake, "Enter in a form field on a listed site", kinds: ["send"])
        fake.pages = ["https://other.example.org/form"]
        try asks(rig, c, fake, try step(rig, c, fake, "key", ["keys": "enter"]), "Enter in a form field on another site")
        // Enter in a card field on that same listed site: a payment, which no grant covers
        fake.pages = ["https://\(site)/form"]
        fake.focusedHit = HitInfo(role: "AXTextField", title: "Card number", pid: 505, bundleID: chrome)
        try asks(rig, c, fake, try step(rig, c, fake, "key", ["keys": "enter"]), "Enter in a card field on a listed site, send granted")
        fake.focusedHit = HitInfo(role: "AXComboBox", title: "Card number", pid: 505, bundleID: chrome)
        try asks(rig, c, fake, try step(rig, c, fake, "key", ["keys": "enter"]), "Enter in a card field with suggestions on a listed site, send granted")
        let (rs, fs) = try rigWith(GrantChoice(hours: 1, kinds: [.delete], sites: true), sites: "\(site)\n")
        fs.pages = ["https://\(site)/form"]
        fs.focusedHit = HitInfo(role: "AXTextField", title: "Name", pid: 505, bundleID: chrome)
        try asks(rs, c, fs, try step(rs, c, fs, "key", ["keys": "enter"]), "Enter in a form field without send ticked")
        // a plain free run (no grant) is as before: Enter in a one-line field runs
        let plain = Rig()
        let fp = FakeLive()
        fp.front = RunningApp(name: "Google Chrome", bundleID: chrome, pid: 505, active: true)
        guard plain.grantFree(callerIn(paneA), live: fp, apps: [chrome])?.freeRun == true else { throw TestFailure(message: "no free run") }
        fp.focusedHit = HitInfo(role: "AXTextField", title: "Name", pid: 505, bundleID: chrome)
        let (e, b) = try step(plain, callerIn(paneA), fp, "key", ["keys": "enter"])
        try expect(e.status == "done" && fp.performed.count == b + 1, "no grant: Enter in a form field runs as before (\(e.status))")
    }

    static func testEnds() throws {
        // The system's sleep notices come in by their own names: each ends as "sleep", its summary says so in words and it
        // is still there when read back from disk; a reason the summary does not know is kept as a plain end.
        for (notice, want) in [("NSWorkspaceWillSleepNotification", "sleep"), ("NSWorkspaceScreensDidSleepNotification", "sleep"),
                               ("NSWorkspaceSessionDidResignActiveNotification", "sleep"), ("something_new", "ended")] {
            let rig = Rig()
            let dir = testDir("ends-\(want)-\(notice.count)")
            rig.broker.journalRunning = dir + "/grants-running.json"
            rig.broker.journalSummaries = dir + "/grant-summaries.json"
            _ = ask(rig, bound(), grant: GrantChoice(hours: 8, kinds: [.send], sites: false), live: FakeLive())
            rig.broker.endAll(reason: Broker.endReason(notice: notice), personDenied: false)
            let kept = GrantJournal.read(dir + "/grant-summaries.json")
            let said = rig.services.summaries.last?.joined(separator: " ") ?? ""
            let strings = GrantStrings.choose(languages: rig.services.languages())
            try expect(rig.policy.lastEndedGrant(for: paneA)?.reason == want && kept.map { $0.reason } == [want]
                       && said.contains(strings.reasons[want] ?? "?") && !said.contains("NSWorkspace"),
                       "\(notice): ends as \(want), its summary is in words and kept on disk (\(kept.map { $0.reason }), \(said))")
        }
        for reason in ["stop_key", "banner_stop", "screen_locked", "sleep", "voice_stop", "shellbot_gone"] {
            let rig = Rig()
            _ = ask(rig, bound(), grant: GrantChoice(hours: 8, kinds: [.send], sites: false), live: FakeLive())
            _ = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: bound())
            rig.broker.endAll(reason: reason, personDenied: reason != "shellbot_gone")
            try expect(rig.policy.grant(for: paneA) == nil && rig.policy.session(for: paneA) == nil, "\(reason): the grant and its session end")
            try expect(rig.policy.lastEndedGrant(for: paneA)?.reason == reason && rig.services.summaries.count == 1, "\(reason): one summary")
            let again = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: bound())
            try expect(again.status != "approved", "\(reason): the next request does not start by itself (\(again.status))")
        }
        // its time: the grant and the session it covers end together
        let rig = Rig()
        _ = ask(rig, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: FakeLive(), minutes: 120)
        guard let g = rig.policy.grant(for: paneA) else { throw TestFailure(message: "no grant") }
        try expect(rig.policy.session(for: paneA)?.expiresAt == rig.clock.t + 7200, "the window's own session keeps its own length")
        rig.clock.t = g.endsAt - 1800
        let r = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true]), caller: bound())
        try expect(r.status == "approved" && rig.policy.session(for: paneA)?.expiresAt == g.endsAt, "a session of the grant never outlasts it")
        rig.clock.t = g.endsAt
        rig.broker.tick()
        try expect(rig.policy.grant(for: paneA) == nil && rig.policy.session(for: paneA) == nil, "at its time the grant and its session end")
        try expect(rig.policy.lastEndedGrant(for: paneA)?.reason == "expired" && rig.services.summaries.count == 1, "one summary, reason expired")
        // the window's own session, longer than the grant, ends with the grant too (stricter than its own length)
        let rig1 = Rig()
        _ = ask(rig1, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: FakeLive(), minutes: 120)
        guard let g1 = rig1.policy.grant(for: paneA) else { throw TestFailure(message: "no grant") }
        rig1.clock.t = g1.endsAt
        rig1.broker.tick()
        try expect(rig1.policy.session(for: paneA) == nil, "the window's 120-minute session ends when its 1-hour grant does")
        // the AI's own stop ends its session, not the person's grant
        let rig2 = Rig()
        _ = ask(rig2, bound(), grant: GrantChoice(hours: 1, kinds: [.send], sites: false), live: FakeLive())
        _ = rig2.broker.handle(line: req("stop"), caller: bound())
        try expect(rig2.policy.session(for: paneA) == nil && rig2.policy.grant(for: paneA) != nil, "mac_stop ends the session only")
    }

    static func testSummary() throws {
        let dir = testDir("grant-summary")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        rig.services.names[mail] = "Mail"
        let fake = FakeLive()
        fake.front = RunningApp(name: "Mail", bundleID: mail, pid: 600, active: true)
        _ = ask(rig, bound(), grant: GrantChoice(hours: 1, kinds: [.send, .delete], sites: false), live: fake)
        let c = bound()
        for title in ["Send", "Send", "Delete", "Next"] {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 600, bundleID: mail)
            _ = try step(rig, c, fake, "click", ["x": 400, "y": 300])
        }
        fake.hit = HitInfo(role: "AXButton", title: "Pay", pid: 600, bundleID: mail)
        try asks(rig, c, fake, try step(rig, c, fake, "click", ["x": 400, "y": 300]), "Pay")
        fake.hit = HitInfo(role: "AXButton", title: "Send", pid: 600, bundleID: "com.apple.systempreferences")
        _ = try step(rig, c, fake, "click", ["x": 400, "y": 300])
        rig.broker.endAll(reason: "stop_key", personDenied: true)
        guard let s = rig.policy.lastEndedGrant(for: paneA) else { throw TestFailure(message: "no summary") }
        try expect(s.stats.steps == 4 && s.stats.asked == 1 && s.stats.refused == 1, "steps, asked, refused: \(s.stats)")
        try expect(s.stats.covered[.send] == [mail: 2] && s.stats.covered[.delete] == [mail: 1] && s.stats.covered[.publish] == nil,
                   "each kind counted per app: \(s.stats.covered)")
        let lines = rig.services.summaries.first ?? []
        try expect(lines.contains("送出（沒問你）：Mail 2") || lines.contains("Send without asking: Mail 2"), "the window names the app and the count: \(lines)")
        try expect(lines.contains("Delete or close without asking: Mail 1"), "and each ticked kind on its own line: \(lines)")
        let files = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }
        let text = files.first.flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        try expect(text.contains("grant_end:stop_key:") && text.contains("covered=[send:com.apple.mail=2;delete:com.apple.mail=1]"),
                   "the log has the summary line")
        try expect(text.contains("\"decision\":\"grant:auto:done:send\"") || text.contains("grant:auto:done"), "each covered step is logged with its kind")
        try expect(text.contains("approved:free=30m:grant=1h:send+delete:sites=0"), "the window's answer is logged with the grant")
        let st = rig.broker.handle(line: req("status"), caller: c)
        try expect(((st.result?["last_grant"] as? [String: Any])?["steps"] as? Int) == 4, "status tells the tab how its last grant went")
    }

    static func testSelectAll() throws {
        let none = PanelBoxes(foreground: false, live: true, free: true, grant: false, kinds: [])
        let all = none.selectingAll
        try expect(all.grant == true && all.kinds == Set(GrantKind.allCases) && all.allShown, "Select all ticks the grant and its three kinds")
        try expect(!PanelBoxes(foreground: true, live: true, free: true, grant: true, kinds: [.send]).allShown, "two kinds left: Select all still has work")
        let notOffered = PanelBoxes(foreground: false, live: true, free: true).selectingAll
        try expect(notOffered.grant == nil && notOffered.kinds.isEmpty, "Select all adds no hand-over where none is offered")
        try expect(!PanelBoxes(foreground: false, live: true, free: false, grant: true).grantAvailable, "without \"don't ask each step\" it does not count")
        let zh = GrantStrings.zhHant.includesLine(Set(GrantKind.allCases)) ?? ""
        try expect(zh.hasPrefix("包含：送出、刪除或關閉、對外發布或分享"), "the warning names all three: \(zh)")
        try expect(GrantStrings.en.includesLine([]) == nil, "nothing ticked: no warning")
        for s in [GrantStrings.en, GrantStrings.zhHant] {
            for word in s == .en ? ["pay", "order", "subscribe", "transfer", "passwords", "terminal", "marks important", "OK or Continue",
                                    "takes no messages"]
                                 : ["付款", "下單", "訂閱", "轉帳", "密碼", "終端機", "AI 自己標重要", "「確定」「Continue」", "不收訊息"] {
                try expect(s.note.contains(word), "the window says \(word) never goes without asking")
            }
        }
    }

    // MARK: background mode

    /// A background request answered in the window: `ticked` is the window's background box.
    private static func askBackground(_ rig: Rig, _ fake: FakeLive, asked: Bool = true, ticked: Bool = true) -> PanelModel? {
        rig.broker.live = fake
        let r = rig.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true, "background": asked]), caller: bound())
        guard let id = r.result?["approval_id"] as? String else { return nil }
        let model = rig.services.presented.last?.model
        rig.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: 30, grant: nil, background: ticked))
        return model
    }

    private static func mailFake() -> FakeLive {
        let fake = FakeLive()
        fake.pids[mail] = 700
        fake.bundles[700] = mail
        fake.appElems[700] = [
            LiveElement(role: "AXButton", title: "Flag", value: "", frame: CGRect(x: 2000, y: 10, width: 40, height: 20), pid: 700, ref: NSObject()),
            LiveElement(role: "AXTextField", title: "Subject", value: "", frame: CGRect(x: 2000, y: 40, width: 200, height: 20), pid: 700, ref: NSObject()),
            LiveElement(role: "AXButton", title: "Send", value: "", frame: CGRect(x: 2000, y: 70, width: 40, height: 20), pid: 700, ref: NSObject()),
        ]
        return fake
    }

    static func testBackgroundMade() throws {
        let rig = Rig()
        let fake = mailFake()
        let model = askBackground(rig, fake)
        try expect(model?.backgroundAsked == true, "the window shows the background box when the AI asked")
        try expect(rig.policy.session(for: paneA)?.background == true, "asked and ticked: a background session")
        let st = rig.broker.handle(line: req("status"), caller: bound())
        try expect((st.result?["session"] as? [String: Any])?["background"] as? Bool == true, "status says background")
        for (asked, ticked, label) in [(false, true, "not asked (whatever the window sends back)"), (true, false, "the person cleared the box")] {
            let r2 = Rig()
            let m = askBackground(r2, mailFake(), asked: asked, ticked: ticked)
            try expect(r2.policy.session(for: paneA)?.background == false, "\(label): an ordinary live session")
            if !asked { try expect(m?.backgroundAsked == false, "not asked: no box in the window") }
        }
        // the look: only a named app, by its own window, no picture and no coordinates
        for (args, label) in [([String: Any](), "no app"), (["app": "com.apple.Notes"], "an app the window did not name")] {
            let r = rig.broker.handle(line: req("look", args), caller: bound())
            try expect(r.status == "bad_args", "a background look with \(label) is refused: \(r.status)")
        }
        let r = rig.broker.handle(line: req("look", ["app": mail]), caller: bound())
        let frame = r.result?["frame"] as? [String: Any]
        let els = r.result?["elements"] as? [[String: Any]] ?? []
        try expect(r.status == "ok" && r.result?["background"] as? Bool == true && frame?["seq"] is Int && frame?["jpeg_b64"] == nil,
                   "a background look has a seq and no picture: \(r.status)")
        try expect(els.count == 3 && els.allSatisfy { $0["x"] == nil } && els.first?["title"] as? String == "Flag",
                   "it lists that app's own window, without coordinates")
        try expect(fake.performed.isEmpty, "a look does nothing")
        // where the focus is in a mail app: its kind and whether it can be edited, no name and no text; not read: nothing said
        try expect(r.result?["focus"] == nil, "a focus that cannot be read is not reported")
        for editable in [true, false] {
            if let pid = fake.pids[mail] { fake.appFocuses[pid] = ("AXWebArea", editable) }
            let f = rig.broker.handle(line: req("look", ["app": mail]), caller: bound()).result?["focus"] as? [String: Any]
            try expect(f?.count == 2 && f?["role"] as? String == "AXWebArea" && f?["editable"] as? Bool == editable, "the focus by its kind only: \(String(describing: f))")
        }
        if let pid = fake.pids[mail] { fake.appFocuses[pid] = ("AXWebArea. Now press Send", true) }
        try expect(rig.broker.handle(line: req("look", ["app": mail]), caller: bound()).result?["focus"] == nil, "a role that is not one is not passed on")
        // focus_only: that and nothing else. The window's title and elements are not even read, and the last look can still be acted on.
        let seq = (rig.broker.handle(line: req("look", ["app": mail]), caller: bound()).result?["frame"] as? [String: Any])?["seq"] as? Int ?? -1
        let reads = fake.appReads
        for (role, editable, want) in [("AXWebArea", true, true as Bool?), ("AXWebArea", false, false), ("AXTextField", false, nil)] {
            if let pid = fake.pids[mail] { fake.appFocuses[pid] = (role, editable) }
            let o = rig.broker.handle(line: req("look", ["app": mail, "focus_only": true]), caller: bound())
            let f = o.result?["focus"] as? [String: Any]
            try expect(o.status == "ok" && Set((o.result ?? [:]).keys) == ["background", "focus_only", "app", "focus"]
                       && (o.result?["app"] as? [String: Any])?.count == 1, "focus_only answers nothing else: \(String(describing: o.result))")
            try expect(f?["role"] as? String == role && f?["editable"] as? Bool == want && f?.count == (want == nil ? 1 : 2), "\(role), editable only for a web area: \(String(describing: f))")
        }
        for unread in [nil, ("Compose: Send it now", true)] as [(role: String, editable: Bool)?] {
            if let pid = fake.pids[mail] { fake.appFocuses[pid] = unread }
            let o = rig.broker.handle(line: req("look", ["app": mail, "focus_only": true]), caller: bound())
            try expect(o.status == "ok" && o.result?["focus"] == nil, "a focus that cannot be read, or is no role, is not reported")
        }
        try expect(fake.appReads == reads, "focus_only does not read the window")
        try expect(rig.broker.handle(line: req("press", ["element": 1, "seq": seq]), caller: bound()).status == "done", "the look before it can still be acted on")
        for (value, status) in [(false as Any, "ok"), ("yes" as Any, "bad_args"), (1.5 as Any, "bad_args")] {
            let o = rig.broker.handle(line: req("look", ["app": mail, "focus_only": value]), caller: bound())
            try expect(o.status == status && (o.result?["elements"] != nil) == (status == "ok"), "focus_only \(value): \(o.status)")
        }
        try expect(rig.broker.handle(line: req("look", ["app": "com.apple.Notes", "focus_only": true]), caller: bound()).status == "bad_args", "only a named app, for the focus too")
        // where it cannot be kept (a session with the whole screen) it is refused, never answered with a picture
        let full = Rig()
        full.grantLive(bound(), live: FakeLive())
        for tool in ["look", "watch"] {
            let o = full.broker.handle(line: req(tool, ["focus_only": true]), caller: bound())
            try expect(o.status == "bad_args" && o.result?["frame"] == nil && o.result?["elements"] == nil, "\(tool) with focus_only outside background mode: \(o.status)")
        }
        fake.pids[mail] = nil
        try expect(rig.broker.handle(line: req("look", ["app": mail]), caller: bound()).status == "app_not_found", "an app that is not running")
        // a grant's later sessions are background ones only when its window's background box was shown and ticked
        for (askedFirst, ticked, want, label) in [(true, true, true, "the box ticked"), (true, false, false, "the box cleared"),
                                                  (false, true, false, "the box never shown")] {
            let rg = Rig()
            rg.broker.live = mailFake()
            let r = rg.broker.handle(line: req("session_request", ["apps": [mail], "reason": "x", "live": true, "background": askedFirst]), caller: bound())
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no window") }
            rg.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: 30,
                                            grant: GrantChoice(hours: 1, kinds: [.send], sites: false), background: ticked))
            // the grant covers a later request only in the mode its window gave: the same mode needs no window ...
            let again = rg.broker.handle(line: req("session_request", ["apps": [mail], "reason": "y", "live": true, "background": want]), caller: bound())
            try expect(again.status == "approved" && rg.policy.session(for: paneA)?.background == want,
                       "\(label): a later request in the grant's mode needs no window and is \(want ? "" : "not ")background (\(again.status))")
            // ... the other mode asks in the window: a background grant never starts a session with the pointer and the
            // whole screen, and an ordinary one is not quietly turned into background either
            let other = rg.broker.handle(line: req("session_request", ["apps": [mail], "reason": "z", "live": true, "background": !want]), caller: bound())
            try expect(other.status == "waiting_for_person" && rg.policy.session(for: paneA)?.byGrant == true
                       && rg.policy.session(for: paneA)?.background == want,
                       "\(label): a later request in the other mode asks the person, the running session unchanged (\(other.status))")
            // allowed without ticking the grant again: the new session is no grant's, so its steps ask as in any session
            guard let oid = other.result?["approval_id"] as? String else { throw TestFailure(message: "no window") }
            rg.services.results[oid]?(.allow(foreground: false, live: true, freeMinutes: 30, grant: nil, background: !want))
            try expect(rg.policy.session(for: paneA)?.grantId == nil && rg.policy.session(for: paneA)?.byGrant == false
                       && rg.policy.grant(for: paneA) != nil,
                       "\(label): that window allowed without the grant box gives a session no grant covers, the grant still running")
            try expect((rg.broker.handle(line: req("status", [:]), caller: bound()).result?["grant"] as? [String: Any])?["background"] as? Bool == want,
                       "\(label): mac_status tells the AI the grant's mode")
        }
    }

    static func testBackgroundSteps() throws {
        let rig = Rig()
        let fake = mailFake()
        _ = askBackground(rig, fake)
        func look() -> Int? { (rig.broker.handle(line: req("look", ["app": mail]), caller: bound()).result?["frame"] as? [String: Any])?["seq"] as? Int }
        guard let seq = look() else { throw TestFailure(message: "no background look") }
        // pointer, keys, opening apps and the picture loop are not part of it
        let others: [(String, [String: Any])] = [("click", ["x": 10, "y": 10]), ("drag", ["x": 1, "y": 1, "x2": 5, "y2": 5]),
                                                 ("scroll", ["x": 1, "y": 1, "dy": 3]), ("type", ["text": "hi"]), ("key", ["keys": "cmd+a"]),
                                                 ("open", ["app": mail]), ("watch", [:])]
        for (tool, args) in others {
            var a = args; a["seq"] = seq; a["intent"] = "x"
            let r = rig.broker.handle(line: req(tool, a), caller: bound())
            try expect(r.status == "background_only", "\(tool) in a background session is refused: \(r.status)")
        }
        try expect(fake.performed.isEmpty, "nothing done")
        // a press by element: no point, compared with the listed element, and the app's window listed again after it
        fake.input = 0   // the person is typing elsewhere: background steps go on
        let p = rig.broker.handle(line: req("press", ["element": 1, "seq": seq, "intent": "flag it"]), caller: bound())
        let c = fake.contexts.last
        try expect(p.status == "done" && fake.performed == ["press"], "a press runs while the person works elsewhere: \(p.status) \(p.error ?? "")")
        try expect(c?.background == true && c?.point == nil && c?.expected?.role == "AXButton" && c?.expected?.title == "Flag",
                   "it is performed in the background, against the listed element, with no point")
        let after = p.result?["frame"] as? [String: Any]
        try expect(p.result?["background"] as? Bool == true && (after?["seq"] as? Int ?? 0) > seq && after?["jpeg_b64"] == nil,
                   "the reply lists the window again with a new seq, no picture")
        guard let seq2 = after?["seq"] as? Int else { throw TestFailure(message: "no seq after") }
        let t = rig.broker.handle(line: req("set_text", ["element": 2, "seq": seq2, "text": "Hello", "intent": "subject"]), caller: bound())
        try expect(t.status == "done" && fake.contexts.last?.background == true, "a set text runs in the background: \(t.status)")
        // a step that asks: the window shows no picture and says why; once allowed it is still done in the background
        guard let seq3 = (t.result?["frame"] as? [String: Any])?["seq"] as? Int else { throw TestFailure(message: "no seq") }
        let before = fake.performed.count
        let send = rig.broker.handle(line: req("press", ["element": 3, "seq": seq3, "intent": "send"]), caller: bound())
        guard send.status == "waiting_for_person", let sid = send.result?["approval_id"] as? String else {
            throw TestFailure(message: "Send did not ask: \(send.status)")
        }
        let m = rig.services.presented.last?.model
        let noPicture = GrantStrings.choose(languages: rig.services.languages()).backgroundNoPicture
        try expect(m?.actionImage == nil && m?.actionLines.contains { $0.text == noPicture } == true, "the step window has no picture and says so")
        try expect(GrantStrings.zhHant.backgroundNoPicture.hasPrefix("背景模式不附畫面") && GrantStrings.en.backgroundNoPicture.hasPrefix("Background mode: no picture"),
                   "in the words decided for it")
        try expect(fake.performed.count == before, "nothing before the answer")
        rig.services.results[sid]?(.allow(foreground: false))
        let done = rig.settle(bound(), sid)
        try expect(fake.performed.count == before + 1 && fake.contexts.last?.background == true && fake.contexts.last?.point == nil,
                   "allowed: done in the background too: \(done.status)")
        // the person switched to the app while the window was open (it has no picture), then allowed: nothing done, the session ends
        do {
            let rf = Rig()
            let ff = mailFake()
            _ = askBackground(rf, ff)
            guard let sq = (rf.broker.handle(line: req("look", ["app": mail]), caller: bound()).result?["frame"] as? [String: Any])?["seq"] as? Int
            else { throw TestFailure(message: "no look") }
            let ask = rf.broker.handle(line: req("press", ["element": 3, "seq": sq, "intent": "send"]), caller: bound())
            guard let aid = ask.result?["approval_id"] as? String else { throw TestFailure(message: "Send did not ask: \(ask.status)") }
            ff.front = RunningApp(name: "Mail", bundleID: mail, pid: 700, active: true)
            rf.services.results[aid]?(.allow(foreground: false))
            let w = rf.settle(bound(), aid)
            try expect(ff.performed.isEmpty && w.status == "background_target_front" && rf.policy.session(for: paneA) == nil,
                       "allowed after switching to the app: nothing done, the session ended (\(w.status))")
        }
        // an element of another app, or after the app came to the front: refused, and the front case ends the session
        guard let seq4 = look() else { throw TestFailure(message: "no look") }
        fake.front = RunningApp(name: "Mail", bundleID: mail, pid: 700, active: true)
        let n = fake.performed.count
        let front = rig.broker.handle(line: req("press", ["element": 1, "seq": seq4, "intent": "x"]), caller: bound())
        try expect(front.status == "background_target_front" && rig.policy.session(for: paneA) == nil && fake.performed.count == n,
                   "the app came to the front: nothing done and the session ended: \(front.status)")
        let rig2 = Rig()
        let fake2 = mailFake()
        _ = askBackground(rig2, fake2)
        fake2.front = RunningApp(name: "Mail", bundleID: mail, pid: 700, active: true)
        let lookFront = rig2.broker.handle(line: req("look", ["app": mail]), caller: bound())
        try expect(lookFront.status == "background_target_front" && rig2.policy.session(for: paneA) == nil, "a look at an app in front ends it too")
    }

    /// The window's grant part, built as the panel builds it: with no list there is no sites box to tick (the first list is
    /// empty, 12/24), only the line that browsers still ask; with a list, one box naming every host, unticked.
    static func testSitesBoxShown() throws {
        func views(_ sites: [SiteRule]) -> (GrantSection, [NSView]) {
            let section = GrantSection(strings: .zhHant, accepts: { _, _ in true }, pressBegan: {}, onChange: {})
            let v = section.build(sites: sites, ignored: 0, label: { text, _ in NSTextField(labelWithString: text) })
            return (section, v)
        }
        func texts(_ v: [NSView]) -> [String] { v.compactMap { ($0 as? NSButton)?.title ?? ($0 as? NSTextField)?.stringValue } }
        let boxPrefix = String(GrantStrings.zhHant.sitesBox.prefix(8))
        let (empty, ev) = views([])
        try expect(!texts(ev).contains { $0.hasPrefix(boxPrefix) } && texts(ev).contains(GrantStrings.zhHant.noSites),
                   "no list: no sites box, only the line that browsers still ask: \(texts(ev))")
        try expect(empty.choice?.sites != true, "no list: Allow never carries the sites")
        let (one, ov) = views([SiteRule(host: site, excluded: ["/static/"])])
        let box = ov.compactMap { $0 as? NSButton }.first { $0.title.hasPrefix(boxPrefix) }
        try expect(box?.title.contains(site) == true && box?.state == .off && one.choice?.sites != true,
                   "a list: one box naming the host, unticked")
    }

    /// The visit's step 6 on the fake: the window allows with a 1-hour grant for delete only, background box ticked; the
    /// AI closes an empty document window of an app it named by the window's close button (no title), in the background:
    /// done without a panel, the reply names "delete", the grant counts it; a step of another kind still asks.
    static func testDeleteGrantClosesInBackground() throws {
        let rig = Rig(), fake = FakeLive(), edit = "com.apple.TextEdit"
        fake.pids[edit] = 710
        fake.bundles[710] = edit
        fake.appElems[710] = [
            LiveElement(role: "AXButton", title: "", value: "", frame: CGRect(x: 2000, y: 10, width: 14, height: 14), pid: 710, ref: NSObject(),
                        subrole: "AXCloseButton"),
            LiveElement(role: "AXButton", title: "Publish", value: "", frame: CGRect(x: 2100, y: 10, width: 40, height: 20), pid: 710, ref: NSObject()),
        ]
        rig.broker.live = fake
        let r = rig.broker.handle(line: req("session_request", ["apps": [edit], "reason": "x", "live": true, "background": true]), caller: bound())
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no window: \(r.status)") }
        rig.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: 30,
                                        grant: GrantChoice(hours: 1, kinds: [.delete], sites: false), background: true))
        try expect(rig.policy.session(for: paneA)?.background == true && rig.policy.grant(for: paneA)?.kinds == [.delete],
                   "a background session and a delete-only grant")
        guard let seq = (rig.broker.handle(line: req("look", ["app": edit]), caller: bound()).result?["frame"] as? [String: Any])?["seq"] as? Int else {
            throw TestFailure(message: "no background look")
        }
        let close = rig.broker.handle(line: req("press", ["element": 1, "seq": seq, "intent": "close the empty window"]), caller: bound())
        try expect(close.status == "done" && fake.performed == ["press"] && fake.contexts.last?.background == true,
                   "the close button is pressed in the background without a panel: \(close.status) \(close.error ?? "")")
        try expect(close.result?["granted"] as? [String] == ["delete"], "the reply names the kind: \(String(describing: close.result?["granted"]))")
        try expect(rig.policy.grant(for: paneA)?.stats.covered[.delete]?[edit] == 1, "the grant's summary counts it for the app")
        guard let seq2 = (close.result?["frame"] as? [String: Any])?["seq"] as? Int else { throw TestFailure(message: "no seq after") }
        let share = rig.broker.handle(line: req("press", ["element": 2, "seq": seq2, "intent": "publish"]), caller: bound())
        try expect(share.status == "waiting_for_person" && fake.performed.count == 1, "a publish step, not ticked, still asks: \(share.status)")
    }

    /// The second round of the review: each word spends money, lets people in or ends an account. With all three kinds ticked,
    /// in every kind of app and on every control, it asks while steps are not asked one by one and no grant covers it, outside a
    /// browser and in a browser on a listed site alike (the empty list would hide a miss there).
    static func testSecondRoundWords() throws {
        let all = Set(GrantKind.allCases)
        let words = ["續訂", "续订", "續費", "升級", "立即升級", "Upgrade", "Renew", "提領", "提款", "Withdraw", "申購", "贖回", "Redeem", "認購",
                     "扣款", "刷卡", "Book now", "預訂", "訂房", "Start free trial", "Rent", "出價", "Bid", "Place bid", "Send bid",
                     "Add collaborator", "Add people", "Add member", "停用帳號", "Deactivate account", "Cancel subscription", "Invite",
                     "Invite member", "邀請成員", "Send money", "Close account", "Delete repository", "Delete this repository",
                     // the third round: roles and access, the listed words' variants, and taking people out
                     "Make admin", "設為管理員", "Change role", "變更權限", "移轉擁有權", "Manage access", "Add to team", "授予存取權",
                     "Add a collaborator", "加入協作者", "Disable account", "停用帐号", "Cancel plan", "End subscription",
                     "Remove member", "移除成員", "Transfer ownership", "免費試用", "無料トライアル"]
        for title in words {
            for c in [Category.general, .communication, .browser, .fileManager] {
                for role in ["AXButton", "AXLink", "AXMenuItem", "AXCheckBox", "AXStaticText"] {
                    let r = LiveRules.stepReasons(category: c, hit: HitInfo(role: role, title: title, pid: 1, bundleID: mail), keys: nil,
                                                  dropCategory: nil, dropHit: nil, verified: true)
                    try expect(!r.isEmpty && LiveRules.stillAsksWhenFree(category: c, role: role, title: title, keys: nil, commit: false),
                               "\(title) (\(role), \(c)) asks in free run: \(r)")
                    try expect(!GrantRules.lets(r, kinds: all, inBrowser: c == .browser, siteListed: true),
                               "\(title) (\(role), \(c)) is never handed over: \(r)")
                }
            }
        }
        for title in ["Current", "Parent folder", "Forbidden", "Torrent"] {
            try expect(!CommitRules.titleIsCommit(title), "\(title) is no money word")
        }
        // Removing a member is access, not a delete: with only delete ticked it still asks.
        for title in ["Remove member", "移除成員"] {
            let r = LiveRules.stepReasons(category: .general, hit: HitInfo(role: "AXButton", title: title, pid: 1, bundleID: mail), keys: nil,
                                          dropCategory: nil, dropHit: nil, verified: true)
            try expect(r.contains(.grantTitle) && !GrantRules.lets(r, kinds: [.delete], inBrowser: false, siteListed: true),
                       "\(title) gives access and is never handed over as a delete: \(r)")
        }
        try expect(GrantStrings.zhHant.publish.contains("合併") && GrantStrings.zhHant.publish.contains("部署")
                   && GrantStrings.en.publish.contains("merge"), "the publish box says it includes merging and deploying")
    }

    /// 必改 3 (甲): a running grant has its badge on the screen with or without a session and keeps the helper from its idle
    /// exit; it ends when its AI program does, with its summary and its grant_end line; the summary is kept on disk until
    /// the person closes it, and an open one keeps the helper too.
    /// Typed text that goes on after a line break asks while a grant runs, whatever kinds are ticked; a line and its Return,
    /// or text without a break, runs as before.
    /// Delete in a mail or chat list (the v0.76 rule) is a delete while a grant runs: covered when delete is ticked, asked when
    /// it is not; in a text field it is typing. The access words of the same review (a member deleted, taken out of an
    /// organization, access granted, ownership moved) and a plan change or a free trial are never handed over, delete ticked.
    static func testDeleteKeyAndAccessWords() throws {
        func mailRig(_ kinds: Set<GrantKind>) -> (Rig, FakeLive) {
            let rig = Rig()
            let fake = FakeLive()
            fake.front = RunningApp(name: "Mail", bundleID: mail, pid: 600, active: true)
            _ = ask(rig, bound(), apps: [mail], grant: GrantChoice(hours: 1, kinds: kinds, sites: false), live: fake)
            return (rig, fake)
        }
        for kinds: Set<GrantKind> in [[.send], [.publish], [.send, .publish]] {
            let (rig, fake) = mailRig(kinds)
            fake.focusedHit = HitInfo(role: "AXTable", title: "", pid: 600, bundleID: mail)
            for keys in ["delete", "forwarddelete", "ctrl+h", "ctrl+d", "ctrl+k"] {
                try asks(rig, bound(), fake, try step(rig, bound(), fake, "key", ["keys": keys]), "\(keys) in the Mail list with \(kinds) ticked")
            }
        }
        let (rig, fake) = mailRig([.delete])
        for role in ["AXTable", "AXRow", "AXOutline"] {
            fake.focusedHit = HitInfo(role: role, title: "", pid: 600, bundleID: mail)
            try runs(try step(rig, bound(), fake, "key", ["keys": "delete"]), fake, "Delete in the Mail list (\(role)), delete ticked", kinds: ["delete"])
        }
        try runs(try step(rig, bound(), fake, "key", ["keys": "ctrl+h"]), fake, "ctrl+h in the Mail list, delete ticked", kinds: ["delete"])
        fake.focusedHit = HitInfo(role: "AXTextArea", title: "Message", pid: 600, bundleID: mail)
        let typing = try step(rig, bound(), fake, "key", ["keys": "delete"])
        try expect(typing.0.status == "done" && typing.0.result?["granted"] == nil,
                   "Delete in the message text is typing: \(typing.0.status) \(String(describing: typing.0.result?["granted"]))")
        for title in ["Delete member", "Remove from organization", "刪除成員", "從組織移除", "踢出成員", "Grant access", "轉移所有權",
                      "Promote to admin", "Change your plan", "무료 체험"] {
            fake.hit = HitInfo(role: "AXButton", title: title, pid: 600, bundleID: mail)
            try asks(rig, bound(), fake, try step(rig, bound(), fake, "click", ["x": 400, "y": 300]), "\(title) with delete ticked")
        }
    }

    static func testTextAfterBreak() throws {
        for (text, want) in [("abc", false), ("abc\n", false), ("abc\r\n", false), ("abc\r", false), ("", false),
                             ("x\nsecond line", true), ("x\r\nsecond", true), ("\n\n", true), ("abc\n\t", true), ("\nabc", true),
                             ("a\rb", true), ("line\n\n", true), ("one\u{2028}two", true), ("one\u{2029}two", true), ("\u{2028}\u{2029}", true),
                             ("one\u{2028}", false), ("one\u{2029}", false), ("a\n\u{301}", true)] {
            try expect(GrantRules.textAfterBreak(text) == want, "\(text.debugDescription): after a break \(want)")
        }
        // every character that is typed as Enter (LiveRules.isBreak), all of Unicode looked through: the same list decides here
        let breaks = (UInt32(0)...0x10FFFF).compactMap(Unicode.Scalar.init).filter(LiveRules.isBreak)
        try expect(breaks.count == 8, "the breaks: \(breaks.map { $0.value })")
        for b in breaks {
            try expect(GrantRules.textAfterBreak("a\(b)b") && !GrantRules.textAfterBreak("a\(b)"), "U+\(String(b.value, radix: 16)) between words counts, at the end not")
        }
        let textEdit = "com.apple.TextEdit"
        let rig = Rig()
        let fake = FakeLive()
        fake.front = RunningApp(name: "TextEdit", bundleID: textEdit, pid: 700, active: true)
        fake.focusedHit = HitInfo(role: "AXTextArea", title: "", pid: 700, bundleID: textEdit)
        _ = ask(rig, bound(), apps: [textEdit], grant: GrantChoice(hours: 1, kinds: [.send, .delete, .publish], sites: false), live: fake)
        for text in ["x\nsecond line", "\n\n\n\n", "hello\r\nworld", "one\u{2028}two", "one\u{2029}two"] {
            try asks(rig, bound(), fake, try step(rig, bound(), fake, "type", ["text": text, "intent": "write"]),
                     "\(text.debugDescription) in TextEdit with every kind ticked")
        }
        for text in ["one line", "one line\n"] {
            let r = try step(rig, bound(), fake, "type", ["text": text, "intent": "write"])
            try expect(r.0.status == "done" && fake.performed.count == r.1 + 1, "\(text.debugDescription) runs as before: \(r.0.status) \(r.0.error ?? "")")
        }
    }

    /// The system's own notice that screens changed, posted for real: the badge and the red banner are built again on the
    /// screens there are now (all far off every real screen here), say what they said, count one per screen, and stay away
    /// once hidden.
    static func testScreensChange() throws {
        func changed() {
            NotificationCenter.default.post(name: NSApplication.didChangeScreenParametersNotification, object: nil)
            RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        }
        let a = NSRect(x: -40000, y: -40000, width: 1440, height: 900), b = NSRect(x: -60000, y: -40000, width: 1280, height: 800)
        let inside = { (r: NSRect, screens: [NSRect]) in screens.contains { $0.contains(r) } }
        // the badge
        let badge = GrantBadge()
        badge.screensNow = { [(a, a)] }
        badge.set(text: "交辦中 · 剩 42 分 · 刪除 · 1 個分頁", stopTitle: "停止")
        let before = badge.shown
        badge.screensNow = { [(a, a), (b, b)] }
        changed(); changed()
        let after = badge.shown
        try expect(before.count == 1 && after.count == 2 && after.allSatisfy { $0.head == before[0].head && $0.rest == before[0].rest }
                   && a.contains(after[0].frame) && b.contains(after[1].frame),
                   "the badge: one per screen, same lines, on its own screen (\(before.map { $0.head }) → \(after.map { $0.head }))")
        badge.set(text: nil, stopTitle: "停止")
        changed()
        try expect(badge.shown.isEmpty, "a badge taken away does not come back when screens change")
        // the red banner: what it said and what it waits for are kept
        for waits in [false, true] {
            let bar = LiveBanner()
            bar.screensNow = { [a] }
            bar.show(zh: true, screens: [a])
            if waits { bar.waiting("等你決定") } else { bar.note("正在讀畫面") }
            let said = bar.shown.map { $0.fact }
            bar.screensNow = { [a, b] }
            changed(); changed()
            try expect(bar.shown.count == 2 && bar.shown.allSatisfy { $0.fact == said[0] && inside($0.text, [a, b]) && inside($0.stop, [a, b]) },
                       "the banner on two screens says \(said) (\(bar.shown.map { $0.fact }))")
            bar.hide()
            changed()
            try expect(bar.shown.isEmpty, "a hidden banner stays hidden when screens change")
        }
    }

    static func testGrantLife() throws {
        let dir = testDir("grant-life"), logDir = testDir("grant-life-log")
        defer { try? FileManager.default.removeItem(atPath: dir); try? FileManager.default.removeItem(atPath: logDir) }
        let rig = Rig(log: AuditLog(dir: logDir))
        let running = dir + "/running.json", kept = dir + "/summaries.json"
        rig.broker.journalRunning = running
        rig.broker.journalSummaries = kept
        var alive = true
        rig.broker.processAlive = { _, _ in alive }
        _ = ask(rig, bound(), grant: GrantChoice(hours: 1, kinds: [.delete], sites: false), live: FakeLive())
        rig.broker.tick()
        let strings = GrantStrings.choose(languages: rig.services.languages())
        try expect(rig.policy.grant(for: paneA) != nil && rig.services.badge == strings.badgeText(kinds: [.delete], minutesLeft: 60, tabs: 1),
                   "a running grant: the badge is on (\(rig.services.badge ?? "none"))")
        for (s, all) in [(GrantStrings.en, "send, delete, publish"), (GrantStrings.zhHant, "送出、刪除、發布")] {
            let text = s.badgeText(kinds: Set(GrantKind.allCases), minutesLeft: 58, tabs: 2)
            let (head, rest) = GrantBadge.lines(text)
            let tw = max((head as NSString).size(withAttributes: [.font: GrantBadge.headFont]).width,
                         (rest as NSString).size(withAttributes: [.font: GrantBadge.restFont]).width)
            let w = GrantBadge.width(text: text, stopTitle: s.badgeStop)
            try expect(head.contains("58") && rest.contains(all) && rest.contains("2") && w > tw + 60 && w < GrantBadge.maxWidth,
                       "the badge's two lines (minutes; the kinds in the language's own way and the tabs) fit whole (\(text), \(w))")
        }
        // Next to the red banner on a 1280-point screen there is room for it; the banner and the badge never overlap.
        let screen = NSRect(x: 0, y: 0, width: 1280, height: 800), visible = NSRect(x: 0, y: 0, width: 1280, height: 775)
        try expect(GrantBadge.room(on: screen, visible: visible) >= GrantBadge.width(text: GrantStrings.en.badgeText(
            kinds: Set(GrantKind.allCases), minutesLeft: 58, tabs: 2), stopTitle: GrantStrings.en.badgeStop),
                   "a 1280-point screen has room for the badge beside the banner")
        // The badge's Stop is the grant's stop (main.swift sets grantStopAction to endAll(grant_stop)).
        let keptStop = grantStopAction
        var stopped = false
        grantStopAction = { stopped = true }
        let (view, _, _) = GrantBadge.content(stopTitle: "Stop", width: 300, target: GrantBadge.shared, action: #selector(GrantBadge.stopClicked))
        (view.subviews.compactMap { $0 as? NSButton }.first)?.performClick(nil)
        grantStopAction = keptStop
        try expect(stopped, "the badge's Stop button calls grantStopAction")
        // The real process check: this process is alive with its own start, not with another start or as a pid that is gone.
        let sys = SystemProcessTable(), me = getpid()
        if let start = sys.info(me)?.start {
            try expect(sys.isAlive(me, start: start) && !sys.isAlive(me, start: start + 1) && !sys.isAlive(99_999_999, start: start),
                       "the real process check: alive with its own start only")
        } else { try expect(false, "the real process table reads this process") }
        try expect(GrantJournal.read(running).map { $0.reason } == ["running"], "the running grant is on disk")
        _ = rig.broker.handle(line: req("stop"), caller: bound())
        rig.broker.tick()
        try expect(rig.policy.sessionCount == 0 && rig.policy.grant(for: paneA) != nil && rig.services.badge != nil && rig.broker.isBusy,
                   "the AI stopped its session: the grant runs on, its badge stays, the helper does not exit when idle")
        alive = false
        rig.broker.tick()
        try expect(rig.policy.grant(for: paneA) == nil && rig.services.badge == nil, "its AI program ended: the grant and the badge are gone")
        try expect(rig.services.summaries.last?.first?.contains(strings.reasons["ai_gone"] ?? "?") == true,
                   "its summary says why: \(rig.services.summaries.last ?? [])")
        try expect(!FileManager.default.fileExists(atPath: running) && GrantJournal.read(kept).map { $0.reason } == ["ai_gone"],
                   "nothing running on disk, the summary kept")
        let logText = (((try? FileManager.default.contentsOfDirectory(atPath: logDir)) ?? []).compactMap {
            try? String(contentsOfFile: logDir + "/" + $0, encoding: .utf8) }).joined()
        try expect(logText.contains("grant_end:ai_gone"), "the log has its grant_end")
        rig.services.summariesOpen = 1
        try expect(rig.broker.isBusy, "a summary on the screen keeps the helper")
        rig.services.summariesOpen = 0
        rig.services.summaryClosers.last?()
        try expect(!FileManager.default.fileExists(atPath: kept) && !rig.broker.isBusy, "closed: the kept copy goes, nothing keeps the helper")
    }

    /// A crash or a kill runs no code: the running entry left on disk becomes the summary at the next start (with its
    /// grant_end line), shown until closed. The file never gives a grant back, and an entry with anything odd is dropped.
    static func testGrantJournal() throws {
        let dir = testDir("grant-journal"), logDir = testDir("grant-journal-log")
        defer { try? FileManager.default.removeItem(atPath: dir); try? FileManager.default.removeItem(atPath: logDir) }
        let running = dir + "/running.json", kept = dir + "/summaries.json"
        var stats = GrantStats()
        stats.sessions = 2; stats.steps = 5; stats.apps = [mail: 5]; stats.covered = [.delete: [mail: 3]]
        let left = GrantSummary(id: "g-0123456789abcdef", pane: PaneIdentity(serverPid: 0, rootPid: 0, rootStart: 0), reason: "running",
                                minutes: 42, kinds: [.delete], stats: stats)
        GrantJournal.write([left], to: running)
        let rig = Rig(log: AuditLog(dir: logDir))
        rig.broker.journalRunning = running
        rig.broker.journalSummaries = kept
        rig.broker.recoverGrants()
        let why = GrantStrings.choose(languages: rig.services.languages()).reasons["helper_ended"] ?? "?"
        try expect(rig.services.summaries.count == 1 && rig.services.summaries[0].first?.contains(why) == true,
                   "the summary of the grant the helper lost: \(rig.services.summaries)")
        try expect(!rig.policy.hasGrant && rig.services.badge == nil, "nothing is restored from the file")
        try expect(!FileManager.default.fileExists(atPath: running) && GrantJournal.read(kept).map { $0.reason } == ["helper_ended"]
                   && GrantJournal.read(kept).first?.stats == stats, "kept as a summary, its counts intact")
        let logText = (((try? FileManager.default.contentsOfDirectory(atPath: logDir)) ?? []).compactMap {
            try? String(contentsOfFile: logDir + "/" + $0, encoding: .utf8) }).joined()
        try expect(logText.contains("grant_end:helper_ended"), "the log has its grant_end")
        let again = Rig()
        again.broker.journalRunning = running
        again.broker.journalSummaries = kept
        again.broker.recoverGrants()
        try expect(again.services.summaries.count == 1, "started again before it was closed: shown again, once")
        // checked field by field
        func bad(_ change: (inout [String: Any]) -> Void) -> Bool {
            var d = left.json
            change(&d)
            try? JSONSerialization.data(withJSONObject: [d]).write(to: URL(fileURLWithPath: running))
            return GrantJournal.read(running).isEmpty
        }
        try expect(!bad { _ in }, "a sound entry is read")
        try expect(bad { $0["id"] = "x" } && bad { $0["ended"] = "pwned" } && bad { $0["kinds"] = ["pay"] } && bad { $0["steps"] = -1 }
                   && bad { $0["steps"] = 10_000_000 } && bad { $0["apps"] = ["not a bundle id": 1] } && bad { $0["minutes"] = 100_000 }
                   && bad { $0["covered"] = ["pay": [mail: 1]] } && bad { $0["sessions"] = "2" }, "an odd field drops the entry")
        try? Data(repeating: 32, count: GrantJournal.maxBytes + 1).write(to: URL(fileURLWithPath: running))
        try expect(GrantJournal.read(running).isEmpty, "a file too big is not read")
    }

    /// Before the first internal site is listed (the list is empty today): ";" and "\\" in a path, as written or decoded, and
    /// an escape that does not decode, never count as listed; an excluded path without a trailing "/" is a plain prefix.
    static func testSitePaths() throws {
        let rules = GrantRules.parseSites("\(site) !/static/webtools/ !/api/screenshot\n").sites
        func listed(_ path: String) -> Bool { GrantRules.siteListed(["https://\(site)\(path)"], sites: rules) }
        try expect(listed("/tools/board/") && listed("/api/other/"), "ordinary paths count")
        for p in ["/static;a=1/webtools/x", "/static%3Ba/webtools/", "/api/line;x/push", "/a%5Cb/", "/a%253Bb/", "/x/%E0%A4%A/",
                  "/static/webtools%00/x", "/tools%0a/board/", "/tools/%7F/", "/tools/%2500/", "/tools/%C2%85/"] {
            try expect(!listed(p), "\(p) does not count")
        }
        try expect(!listed("/static/webtools/page.html") && !listed("/api/screenshot/") && !listed("/api/screenshot-service/x")
                   && !listed("/api/screenshots"), "the excluded paths, the one without a slash as a prefix")
        try expect(GrantRules.parseSites("\(site) !/a;b/\n").sites.isEmpty, "an exclusion with \";\" makes the line not count")
    }

    /// The background step window says which window (its title) and, in a browser, which site (the host only), as one line each.
    static func testBackgroundWindowAndSite() throws {
        let chrome = "com.google.Chrome"
        let rig = Rig(), fake = FakeLive()
        fake.pids[chrome] = 720
        fake.bundles[720] = chrome
        fake.appElems[720] = [LiveElement(role: "AXButton", title: "Send", value: "", frame: CGRect(x: 2000, y: 10, width: 40, height: 20),
                                          pid: 720, ref: NSObject())]
        fake.windowTitleText = "Re: the quarter\nnext line"
        fake.pages = ["https://mail.example.com/u/0/#inbox"]
        rig.broker.live = fake
        let r = rig.broker.handle(line: req("session_request", ["apps": [chrome], "reason": "x", "live": true, "background": true]), caller: bound())
        guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no window") }
        rig.services.results[id]?(.allow(foreground: false, live: true, freeMinutes: 30, grant: nil, background: true))
        guard let seq = (rig.broker.handle(line: req("look", ["app": chrome]), caller: bound()).result?["frame"] as? [String: Any])?["seq"] as? Int else {
            throw TestFailure(message: "no background look")
        }
        let send = rig.broker.handle(line: req("press", ["element": 1, "seq": seq, "intent": "send"]), caller: bound())
        try expect(send.status == "waiting_for_person", "a send in a browser asks: \(send.status)")
        let gs = GrantStrings.choose(languages: rig.services.languages())
        let texts = rig.services.presented.last?.model.actionLines.map { $0.text } ?? []
        try expect(texts.contains(String(format: gs.backgroundWindow, "Re: the quarter next line")), "the window's title, one line: \(texts)")
        try expect(texts.contains(String(format: gs.backgroundSite, "mail.example.com")), "the site's host only: \(texts)")
        fake.pages = nil
        if let sid = send.result?["approval_id"] as? String { rig.services.results[sid]?(.deny); _ = rig.settle(bound(), sid) }
    }
}
