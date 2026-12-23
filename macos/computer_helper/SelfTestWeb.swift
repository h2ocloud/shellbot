import CoreGraphics
import Foundation

// Self-test of LiveWeb.swift: what the helper opens in a browser and puts back, and the steps that ask because a name is missing.

private let chrome = "com.google.Chrome"
private let slack = "com.example.chatty"

private final class FakePages: PageSwitch {
    var value: [Int32: Bool] = [:]
    var start: [Int32: UInt64] = [:]
    var silent: Set<Int32> = []
    var screenReader = false
    var turns: [String] = []
    func isOn(_ pid: Int32) -> Bool? { silent.contains(pid) ? nil : (value[pid] ?? false) }
    func turn(_ on: Bool, _ pid: Int32) {
        turns.append("\(pid)\(on ? "+" : "-")")
        if !silent.contains(pid) { value[pid] = on }
    }
    func started(_ pid: Int32) -> UInt64 { start[pid] ?? 0 }
}

extension SelfTest {
    static let webTests: [(String, () throws -> Void)] = [
        ("test_page_names_open_only_in_a_session_and_only_what_the_helper_opened_is_closed", testPageNamesOpenAndClose),
        ("test_page_names_left_by_a_crash_are_closed_by_the_next_helper_and_never_in_another_process", testPageNamesAfterACrash),
        ("test_page_names_a_browser_that_does_not_answer_is_tried_again", testPageNamesRetry),
        ("test_a_step_in_a_page_without_a_name_asks_for_every_kind_of_action", testNamelessSteps),
        ("test_a_named_button_a_field_and_scrolling_in_a_page_run_without_a_question", testNamedSteps),
        ("test_keys_that_only_move_run_and_all_others_need_a_known_focus", testOnlyMoves),
        ("test_an_answer_about_a_point_counts_only_once_it_settled", testSettled),
        ("test_a_web_app_asks_at_every_step_that_acts", testWebApp),
        ("test_an_element_that_changed_since_it_was_listed_is_judged_by_both_names", testChangedElement),
        ("test_every_session_end_closes_the_pages_and_every_step_looks_again", testPagesFollowTheSession),
        ("test_a_drag_is_judged_at_both_ends_refusals_questions_and_the_sessions_apps", testDropEnd),
        ("test_a_browser_no_list_names_or_one_that_opens_https_links_asks_like_any_browser", testUnlistedBrowsers),
        ("test_in_a_page_a_key_or_text_on_something_that_is_not_a_text_field_asks", testPageKeys),
    ]

    private static func pageFile(_ name: String) -> String { testDir(name) + "/page-names" }

    static func testPageNamesOpenAndClose() throws {
        let c = FakePages(), file = pageFile("pages")
        c.start = [10: 1, 11: 2, 12: 3]
        c.value = [11: true]            // someone else (VoiceOver, a window tool) opened this one
        let p = PageNames(control: c, file: file)
        try expect(!p.open(10) && c.turns.isEmpty, "no session: nothing is opened")
        p.begin()
        try expect(p.open(10), "the first time its page has to be waited for")
        try expect(!p.open(10) && c.turns == ["10+"], "set once, waited for once: \(c.turns)")
        try expect(p.open(11) && c.turns == ["10+"], "one that is on already is left alone")
        let mode = (try? FileManager.default.attributesOfItem(atPath: file))?[.posixPermissions] as? Int
        try expect(mode == 0o600, "the note is private: \(String(describing: mode))")
        let text = String(data: FileManager.default.contents(atPath: file) ?? Data(), encoding: .utf8) ?? ""
        try expect(text.contains("10") && !text.contains("11"), "the note names only the one the helper opened: \(text)")
        c.value[10] = false             // the browser dropped it by itself
        _ = p.open(10)
        try expect(c.value[10] == true, "a step finds it off: on again")
        c.start[10] = 99                // restarted during the session, same number
        c.value[10] = false
        try expect(p.open(10), "a restarted browser is a new one: opened and waited for again")
        p.end()
        try expect(c.value[10] == false && c.value[11] == true, "the end closes only what the helper opened")
        try expect(!FileManager.default.fileExists(atPath: file), "nothing left to remember")
        try expect(!p.open(12) && c.value[12] == nil, "nothing is opened after the end")
        // VoiceOver came on during the session: it needs the same setting.
        p.begin(); _ = p.open(12)
        c.screenReader = true
        p.end()
        try expect(c.value[12] == true && !FileManager.default.fileExists(atPath: file), "VoiceOver keeps it")
    }

    static func testPageNamesAfterACrash() throws {
        let c = FakePages(), file = pageFile("crash")
        c.start = [20: 1, 21: 2, 22: 3]
        let p = PageNames(control: c, file: file)
        p.begin(); _ = p.open(20); _ = p.open(21); _ = p.open(22)
        // The helper is gone without a word. 21 quit; its number now belongs to another program.
        c.start[21] = 77; c.value[21] = true
        c.start[22] = nil
        c.turns = []
        let next = PageNames(control: c, file: file)
        next.recover()
        try expect(c.value[20] == false, "the next helper closes what was left open")
        try expect(c.turns == ["20-"] && c.value[21] == true, "never in another process: \(c.turns)")
        try expect(!FileManager.default.fileExists(atPath: file), "and forgets it")
        try Data("not json".utf8).write(to: URL(fileURLWithPath: file))
        c.turns = []
        next.recover()
        try expect(c.turns.isEmpty && !FileManager.default.fileExists(atPath: file), "a broken note is dropped")
    }

    static func testPageNamesRetry() throws {
        let c = FakePages(), file = pageFile("retry")
        c.start = [30: 1]
        let p = PageNames(control: c, file: file, retryAfter: 0.05)
        p.begin(); _ = p.open(30)
        c.silent = [30]
        p.end()
        try expect(FileManager.default.fileExists(atPath: file), "no answer: still remembered")
        c.silent = []
        c.value[30] = true
        for _ in 0..<100 where FileManager.default.fileExists(atPath: file) { usleep(10_000) }
        try expect(c.value[30] == false && !FileManager.default.fileExists(atPath: file), "closed once it answers")
        c.silent = [30]
        p.begin()
        try expect(!p.open(30) && !FileManager.default.fileExists(atPath: file), "one that does not answer is not opened: its steps ask")
    }

    /// A free-run session in Chrome, and a step in it.
    private static func pageRig(_ log: AuditLog? = nil) throws -> (Rig, FakeLive, (String, [String: Any]) throws -> Reply) {
        let rig = log.map { Rig(log: $0) } ?? Rig()
        let fake = FakeLive()
        fake.front = RunningApp(name: "Chrome", bundleID: chrome, pid: 500, active: true)
        fake.bundles[500] = chrome
        rig.grantFree(callerIn(paneA), live: fake)
        return (rig, fake, { tool, args in
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            return rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
        })
    }

    /// Asks the person: the answer here is no, so the next step is free to come.
    private static func asked(_ rig: Rig, _ r: Reply) -> Bool {
        guard r.status == "waiting_for_person", let id = r.result?["approval_id"] as? String else { return false }
        rig.services.results[id]?(.deny)
        _ = rig.settle(callerIn(paneA), id)
        return true
    }

    private static func inPage(_ role: String, _ title: String, inner: [String] = []) -> HitInfo {
        HitInfo(role: role, title: title, pid: 500, bundleID: chrome, inner: inner)
    }

    static func testNamelessSteps() throws {
        let dir = testDir("noname")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let (rig, fake, step) = try pageRig(AuditLog(dir: dir))
        var asked = 0
        func asks(_ tool: String, _ args: [String: Any], _ line: (PanelStrings) -> String, _ label: String) throws {
            let before = fake.performed.count
            let r = try step(tool, args)
            try expect(r.status == "waiting_for_person" && r.result?["no_name"] as? Bool == true, "\(label) asks and says why: \(r.status) \(r.error ?? "")")
            try expect(r.result?["unread"] == nil, "\(label): not the screen-edge word")
            try expect(fake.performed.count == before, "\(label): nothing done before the answer")
            if let m = rig.services.presented.last?.model {
                try expect(m.actionLines.contains { $0.warn && $0.text == line(m.strings) }, "\(label): the window says so")
            }
            guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
            rig.services.results[id]?(.deny)
            _ = rig.settle(callerIn(paneA), id)
            asked += 1
        }
        let at: [String: Any] = ["x": 400, "y": 300]
        for (hit, label) in [
            (inPage("AXWebArea", "Repository settings"), "the page's frame, with the page's title"),
            (inPage("AXWindow", "Repository settings"), "the window's frame"),
            (inPage("AXButton", ""), "a button without a name"),
            (inPage("AXButton", "\u{E872}"), "a button named by an icon font's glyph"),
            (inPage("AXButton", "\u{200B} "), "a button named by nothing visible"),
            (inPage("AXGroup", ""), "a bare group"),
        ] {
            fake.hit = hit
            try asks("click", at, { $0.noNameWarn }, label)
        }
        fake.hit = inPage("AXButton", "Next")
        fake.hits = [1000: inPage("AXGroup", "")]
        try asks("drag", ["x": 400, "y": 300, "x2": 800, "y2": 500], { $0.noNameWarn }, "a drag that ends on something without a name")
        fake.hits = [:]
        let focuses: [(HitInfo?, String)] = [(nil, "no focus"), (inPage("AXWebArea", "Repository settings"), "the page itself"), (inPage("AXButton", ""), "a button without a name")]
        for (f, label) in focuses {
            fake.focusedHit = f
            for k in ["space", "tab", "shift+tab", "return", "delete", "forwarddelete", "d", "cmd+s"] { try asks("key", ["keys": k], { $0.noFocusWarn }, "\(k) on \(label)") }
            try asks("type", ["text": "hello"], { $0.noFocusWarn }, "typing on \(label)")
        }
        fake.elems = [LiveElement(role: "AXButton", title: "", value: "", frame: CGRect(x: 10, y: 10, width: 40, height: 20), pid: 500, ref: NSObject())]
        try asks("press", ["element": 1], { $0.noNameWarn }, "press on an element without a name")
        try asks("set_text", ["element": 1, "text": "x"], { $0.noNameWarn }, "set_text on something that is no field")
        let lines = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }.flatMap {
            ((try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8)) ?? "").split(separator: "\n")
        }
        try expect(lines.filter { $0.contains("waiting_for_person:no_name") }.count == asked, "each is counted in the log: \(asked)")
    }

    static func testNamedSteps() throws {
        let (rig, fake, step) = try pageRig()
        func runs(_ tool: String, _ args: [String: Any], _ label: String) throws {
            let r = try step(tool, args)
            try expect(r.status == "done", "\(label) runs: \(r.status) \(r.error ?? "")")
        }
        let at: [String: Any] = ["x": 400, "y": 300]
        for hit in [inPage("AXButton", "Next"), inPage("AXLink", "第 2 頁"), inPage("AXTextField", ""), inPage("AXTextArea", ""), inPage("AXGroup", "", inner: ["Details"])] {
            fake.hit = hit
            try runs("click", at, "a click on \(hit.role) \(hit.names)")
        }
        fake.hit = inPage("AXWebArea", "A page")
        try runs("scroll", ["x": 400, "y": 300, "dy": 5], "scrolling over the page")
        fake.focusedHit = inPage("AXTextField", "")
        try runs("type", ["text": "hello world"], "typing into a field without a name")
        for k in ["tab", "delete", "space"] { try runs("key", ["keys": k], "\(k) in a field") }
        fake.focusedHit = inPage("AXCheckBox", "Remember me")
        for k in ["tab", "space"] { try runs("key", ["keys": k], "\(k) on a named box") }
        // The other rules stay: a name that is read still decides.
        fake.hit = inPage("AXButton", "Delete this repository")
        let r = try step("click", at)
        try expect(asked(rig, r) && r.result?["no_name"] == nil, "a Delete button asks for its own name")
        fake.focusedHit = inPage("AXButton", "Delete")
        try expect(asked(rig, try step("type", ["text": "a b"])), "a typed space presses the focused button: its name asks")
        let letters = try step("type", ["text": "ab"])
        try expect(letters.result?["page_key"] as? Bool == true && asked(rig, letters), "letters on a button can be the page's shortcuts: asks")
        // Outside a page nothing changes: an app's button without a name runs as before.
        fake.hit = HitInfo(role: "AXButton", title: "", pid: 321, bundleID: "com.apple.TextEdit")
        try runs("click", at, "an unnamed button in TextEdit")
    }

    static func testOnlyMoves() throws {
        for k in ["escape", "up", "down", "left", "right", "pagedown", "pageup", "home", "end", "shift+down", "cmd+c"] {
            try expect(LiveRules.onlyMoves(k, browser: true) && LiveRules.onlyMoves(k, browser: false), "\(k) only moves")
        }
        for k in ["cmd+l", "cmd+t", "cmd+r", "cmd+f", "cmd+1", "ctrl+tab"] {
            try expect(LiveRules.onlyMoves(k, browser: true) && !LiveRules.onlyMoves(k, browser: false), "\(k) is a browser's own")
        }
        for k in ["tab", "shift+tab", "space", "return", "delete", "a", "#", "cmd+return", "cmd+v", "cmd+s", "cmd+shift+r", "cmd+option+escape", "cmd+down", "ctrl+a", "nonsense"] {
            try expect(!LiveRules.onlyMoves(k, browser: true), "\(k) needs a known focus")
        }
        try expect(LiveRules.opensOnRequest(bundleID: chrome) && LiveRules.opensOnRequest(bundleID: "com.microsoft.edgemac"), "Chromium browsers open on request")
        for id in ["com.apple.Safari", "org.mozilla.firefox", "com.apple.TextEdit", nil] { try expect(!LiveRules.opensOnRequest(bundleID: id), "\(id ?? "nil") is not asked") }
    }

    static func testSettled() throws {
        let cancel = inPage("AXButton", "Cancel"), delete = inPage("AXButton", "Delete all"), frame = inPage("AXWebArea", "A page")
        func run(_ answers: [HitInfo?]) -> (HitInfo?, Int) {
            var i = 0
            let r = LiveRules.settled(answers[0]) { i += 1; return answers[min(i, answers.count - 1)] }
            return (r, i)
        }
        var (h, n) = run([cancel, delete])
        try expect(h == delete, "a dialog opened over Cancel: the late answer counts, not the first")
        (h, n) = run([frame, cancel])
        try expect(h == cancel, "the frame first, then the button")
        (h, n) = run([cancel])
        try expect(h == cancel && n == 2, "a steady answer takes three reads: \(n)")
        (h, n) = run([cancel, cancel, delete])
        try expect(h == delete, "twice the old answer is not settled yet")
        var flip = false
        let never = LiveRules.settled(cancel) { flip.toggle(); return flip ? delete : cancel }
        try expect(never?.unread == true, "one that never settles is unread")
        try expect(LiveRules.settled(nil) { nil } == nil, "nothing there stays nothing")
        // An unread answer in a page asks, whatever its name says.
        let (_, fake, step) = try pageRig()
        fake.hit = never
        let r = try step("click", ["x": 400, "y": 300])
        try expect(r.status == "waiting_for_person" && r.result?["no_name"] as? Bool == true, "and the step asks, and says the name was not read")
    }

    static func testWebApp() throws {
        try expect(LiveRules.isWebApp(bundleID: slack, frameworks: ["Mantle.framework", "Electron Framework.framework"]), "Electron, by its framework")
        try expect(LiveRules.isWebApp(bundleID: slack, frameworks: ["Chromium Embedded Framework.framework"]), "CEF")
        try expect(!LiveRules.isWebApp(bundleID: slack, frameworks: ["Sparkle.framework"]) && !LiveRules.isWebApp(bundleID: nil, frameworks: []), "an ordinary app is not one")
        for free in [true, false] {
            let rig = Rig()
            let fake = FakeLive()
            fake.front = RunningApp(name: "Chatty", bundleID: slack, pid: 600, active: true)
            fake.bundles[600] = slack
            fake.webAppIDs = [slack]
            if free { rig.grantFree(callerIn(paneA), live: fake) } else { rig.grantLive(callerIn(paneA), live: fake) }
            func step(_ tool: String, _ args: [String: Any]) throws -> Reply {
                guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
                var a = args; a["seq"] = seq
                return rig.broker.handle(line: req(tool, a), caller: callerIn(paneA))
            }
            fake.hit = HitInfo(role: "AXButton", title: "Next", pid: 600, bundleID: slack)
            fake.focusedHit = HitInfo(role: "AXTextArea", title: "Note", pid: 600, bundleID: slack)
            fake.elems = [LiveElement(role: "AXButton", title: "Next", value: "", frame: CGRect(x: 10, y: 10, width: 40, height: 20), pid: 600, ref: NSObject())]
            let acts: [(String, [String: Any])] = [("click", ["x": 400, "y": 300]), ("type", ["text": "hi"]), ("key", ["keys": "tab"]), ("press", ["element": 1])]
            for (tool, args) in acts {
                let r = try step(tool, args)
                try expect(r.status == "waiting_for_person" && r.result?["no_name"] as? Bool == true, "\(tool) asks (free=\(free)): \(r.status)")
                if let m = rig.services.presented.last?.model { try expect(m.actionLines.contains { $0.text == m.strings.webAppWarn }, "\(tool): the window says why") }
                guard let id = r.result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
                rig.services.results[id]?(.deny)
                _ = rig.settle(callerIn(paneA), id)
            }
            try expect(try step("scroll", ["x": 400, "y": 300, "dy": 3]).status == "done", "scrolling does not ask (free=\(free))")
            try expect(try step("key", ["keys": "down"]).status == "done", "an arrow does not ask (free=\(free))")
        }
    }

    static func testChangedElement() throws {
        let (rig, fake, step) = try pageRig()
        let listed = LiveElement(role: "AXButton", title: "Next", value: "", frame: CGRect(x: 10, y: 10, width: 40, height: 20), pid: 500, ref: NSObject())
        fake.elems = [listed]
        fake.hit = inPage("AXButton", "Next")
        try expect(try step("press", ["element": 1]).status == "done", "unchanged: runs")
        fake.changedTo = LiveElement(role: "AXButton", title: "Delete", value: "", frame: listed.frame, pid: 500, ref: listed.ref)
        try expect(asked(rig, try step("press", ["element": 1])), "it is a Delete button now: asks")
        fake.elems = [LiveElement(role: "AXButton", title: "Delete", value: "", frame: listed.frame, pid: 500, ref: listed.ref)]
        fake.changedTo = listed
        try expect(asked(rig, try step("press", ["element": 1])), "it was one when it was listed: asks")
        fake.elems = [listed]
        fake.gone = true
        let r = try step("press", ["element": 1])
        try expect(asked(rig, r) && r.result?["no_name"] as? Bool == true, "it is gone: asks")
    }

    static func testPagesFollowTheSession() throws {
        let (rig, fake, step) = try pageRig()
        fake.hit = inPage("AXButton", "Next")
        fake.opened = []
        _ = rig.lookSeq(callerIn(paneA))
        try expect(fake.opened == [true], "a look has the page opened, and waits for it: \(fake.opened)")
        fake.opened = []
        _ = try step("click", ["x": 400, "y": 300])
        try expect(fake.opened.count == 3 && fake.opened[1], "so does each step, before it judges: \(fake.opened)")
        // PageNames hangs on the banner's switch (RealLiveBackend.setBanner): every end must reach it.
        let ends: [(String, (Rig) -> Void)] = [
            ("the stop key", { $0.broker.endAll(reason: "stop_key", personDenied: true) }),
            ("the lock screen", { $0.broker.endAll(reason: "screen_locked", personDenied: false) }),
            ("ShellBot is gone", { $0.broker.shellBotGone() }),
            ("the AI's own stop", { _ = $0.broker.handle(line: req("stop"), caller: callerIn(paneA)) }),
            ("the time is up", { $0.clock.t += 86_400; $0.broker.tick() }),
        ]
        for (label, end) in ends {
            let (rig, fake, _) = try pageRig()
            try expect(fake.banner, "\(label): on during the session")
            end(rig)
            try expect(!fake.banner, "\(label): off, before the call returns")
        }
    }

    // MARK: 12/24 review: a drag's drop end, browsers no list names, keys on a page

    private static func stepper(_ rig: Rig, _ fake: FakeLive) -> (String, [String: Any]) throws -> (Reply, Int) {
        { tool, args in
            guard let seq = rig.lookSeq(callerIn(paneA)) else { throw TestFailure(message: "no seq") }
            var a = args; a["seq"] = seq
            let before = fake.performed.count
            return (rig.broker.handle(line: req(tool, a), caller: callerIn(paneA)), before)
        }
    }

    /// Asks with that line in the window and nothing done; answered no.
    private static func asksWith(_ rig: Rig, _ fake: FakeLive, _ r: (Reply, Int), _ label: String, _ line: ((PanelStrings) -> String)?) throws {
        guard r.0.status == "waiting_for_person", let id = r.0.result?["approval_id"] as? String else {
            throw TestFailure(message: "\(label) did not ask: \(r.0.status) \(r.0.error ?? "")")
        }
        try expect(fake.performed.count == r.1, "\(label): nothing done before the answer")
        if let line = line, let m = rig.services.presented.last?.model {
            try expect(m.actionLines.contains { $0.warn && $0.text == line(m.strings) }, "\(label): the window says why \(m.actionLines.map { $0.text })")
        }
        rig.services.results[id]?(.deny)
        _ = rig.settle(callerIn(paneA), id)
    }

    static func testDropEnd() throws {
        let start = HitInfo(role: "AXStaticText", title: "Notes for Monday", pid: 321, bundleID: "com.apple.TextEdit")
        func at(_ id: String?, _ role: String = "AXGroup", _ title: String = "Upload here") -> HitInfo {
            HitInfo(role: role, title: title, pid: 610, bundleID: id)
        }
        let drag: [String: Any] = ["x": 400, "y": 300, "x2": 800, "y2": 500]
        let scope = ["com.apple.TextEdit", "com.google.Chrome", "com.apple.Safari", "org.mozilla.firefox", "com.apple.Terminal", "com.figma.Desktop"]
        let rig = Rig()
        let fake = FakeLive()
        fake.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        fake.webAppIDs = ["com.figma.Desktop"]
        guard rig.grantFree(callerIn(paneA), live: fake, apps: scope)?.freeRun == true else { throw TestFailure(message: "no free run") }
        let step = stepper(rig, fake)
        fake.hit = start
        for (id, label, line) in [("com.apple.Safari", "into Safari", { (s: PanelStrings) in s.browserEveryStep }),
                                  ("org.mozilla.firefox", "into Firefox", { (s: PanelStrings) in s.browserEveryStep }),
                                  ("com.apple.Notes", "into Notes, an app the session did not list", { (s: PanelStrings) in s.outsideApps }),
                                  ("com.apple.Terminal", "into Terminal", { (s: PanelStrings) in s.freeStillAsks }),
                                  ("com.figma.Desktop", "into a web app", { (s: PanelStrings) in s.webAppWarn })] {
            fake.hits = [1000: at(id)]
            try asksWith(rig, fake, try step("drag", drag), "a drag from TextEdit \(label)", line)
            let m = rig.services.presented.last?.model
            try expect(m?.actionLines.contains { $0.warn && $0.text.contains("→") && $0.text.contains(id) } == true, "\(label): the window names the app it lands in")
        }
        for (id, label) in [("com.apple.systempreferences", "System Settings"), ("com.1password.1password", "1Password"),
                            ("com.apple.keychainaccess", "Keychain Access"), ("com.apple.stocks", "a finance app (free run)")] {
            fake.hits = [1000: at(id)]
            let (r, before) = try step("drag", drag)
            try expect(r.status == "blocked_app" && fake.performed.count == before, "a drop into \(label) is refused: \(r.status)")
        }
        fake.hits = [1000: at(nil)]
        let (unknown, b0) = try step("drag", drag)
        try expect(unknown.status == "app_unknown" && fake.performed.count == b0, "a drop whose app cannot be told is refused: \(unknown.status)")
        for (id, label) in [("com.google.Chrome", "a named area in Chrome"), ("com.apple.TextEdit", "a named area in TextEdit")] {
            fake.hits = [1000: at(id)]
            let (r, before) = try step("drag", drag)
            try expect(r.status == "done" && fake.performed.count == before + 1, "a drop on \(label) runs as before: \(r.status)")
        }
        // Without "don't ask each step": the same refusals; the drop's app kind asks as a step there would.
        let plain = Rig()
        let f2 = FakeLive()
        f2.front = RunningApp(name: "TextEdit", bundleID: "com.apple.TextEdit", pid: 321, active: true)
        plain.grantLive(callerIn(paneA), live: f2)
        let step2 = stepper(plain, f2)
        f2.hit = start
        for id in ["com.apple.Safari", "com.apple.stocks", "com.apple.Terminal", "com.apple.mail"] {
            f2.hits = [1000: at(id)]
            try asksWith(plain, f2, try step2("drag", drag), "plain session: a drop into \(id)", nil)
        }
        for id in ["com.apple.systempreferences", "com.bitwarden.desktop"] {
            f2.hits = [1000: at(id)]
            let (r, before) = try step2("drag", drag)
            try expect(r.status == "blocked_app" && f2.performed.count == before, "plain session: a drop into \(id) is refused: \(r.status)")
        }
        f2.hits = [1000: at("com.apple.Notes")]
        let (notes, b1) = try step2("drag", drag)
        try expect(notes.status == "done" && f2.performed.count == b1 + 1, "plain session: a drop on a named area in Notes runs, as a click there would: \(notes.status)")
    }

    static func testUnlistedBrowsers() throws {
        defer { WebOpeners.shared.set(nil) }
        let listed = ["org.chromium.Chromium", "company.thebrowser.dia", "com.kagi.kagimacOS", "app.zen-browser.zen",
                      "com.duckduckgo.macos.browser", "org.mozilla.nightly", "org.torproject.torbrowser"]
        for id in listed { try expect(LiveRules.category(bundleID: id) == .browser, "\(id) is a browser") }
        for id in ["org.chromium.Chromium", "company.thebrowser.dia", "net.imput.helium"] {
            try expect(LiveRules.opensOnRequest(bundleID: id), "\(id) keeps its page names closed until asked")
        }
        for id in ["org.mozilla.nightly", "org.torproject.torbrowser", "com.kagi.kagimacOS", "com.duckduckgo.macos.browser"] {
            try expect(!LiveRules.opensOnRequest(bundleID: id), "\(id) shows its pages without being asked")
        }
        WebOpeners.shared.set(["com.example.NewBrowser", "com.apple.stocks", "com.apple.Terminal", "com.apple.mail"])
        WebOpeners.shared.refreshIfStale(now: 1e12)
        try expect(LiveRules.category(bundleID: "com.example.NewBrowser") == .browser, "an app that opens https links is a browser")
        try expect(!LiveRules.opensOnRequest(bundleID: "com.example.NewBrowser"), "...but its page names are not opened")
        try expect(LiveRules.category(bundleID: "com.apple.stocks") == .finance && LiveRules.category(bundleID: "com.apple.Terminal") == .powerTool
                   && LiveRules.category(bundleID: "com.apple.mail") == .communication, "a listed kind stays: the https list only adds")
        try expect(LiveRules.category(bundleID: "com.apple.TextEdit") == .general, "an app on neither list stays general")
        let rig = Rig()
        let fake = FakeLive()
        guard rig.grantFree(callerIn(paneA), live: fake)?.freeRun == true else { throw TestFailure(message: "no free run") }
        let step = stepper(rig, fake)
        for id in ["org.chromium.Chromium", "company.thebrowser.dia", "com.example.NewBrowser"] {
            fake.front = RunningApp(name: id, bundleID: id, pid: 520, active: true)
            fake.bundles[520] = id
            for title in ["Next", ""] {
                fake.hit = HitInfo(role: "AXButton", title: title, pid: 520, bundleID: id)
                try asksWith(rig, fake, try step("click", ["x": 400, "y": 300]), "a \(title.isEmpty ? "nameless" : "named") button in \(id)",
                             { $0.browserEveryStep })
            }
        }
        let plain = Rig()
        let f2 = FakeLive()
        plain.grantLive(callerIn(paneA), live: f2)
        f2.hit = HitInfo(role: "AXButton", title: "Next", pid: 520, bundleID: "org.chromium.Chromium")
        try asksWith(plain, f2, try stepper(plain, f2)("click", ["x": 400, "y": 300]), "plain session: a named button in Chromium", nil)
    }

    static func testPageKeys() throws {
        let dir = testDir("pagekey")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let (rig, fake, step) = try pageRig(AuditLog(dir: dir))
        var asked = 0
        func asks(_ tool: String, _ args: [String: Any], _ label: String) throws {
            let before = fake.performed.count
            let r = try step(tool, args)
            try expect(r.result?["page_key"] as? Bool == true, "\(label): says why: \(r.status) \(r.result ?? [:])")
            try asksWith(rig, fake, (r, before), label, { $0.pageKeyWarn })
            asked += 1
        }
        func runs(_ tool: String, _ args: [String: Any], _ label: String) throws {
            let r = try step(tool, args)
            try expect(r.status == "done", "\(label) runs: \(r.status) \(r.error ?? "")")
        }
        fake.focusedHit = inPage("AXRow", "Message from a friend")
        for k in ["e", "shift+3", "delete", "j", "return", "cmd+shift+e"] { try asks("key", ["keys": k], "\(k) on a named row") }
        for t in ["#", "e", "a b"] { try asks("type", ["text": t], "typing \(t) on a named row") }
        fake.focusedHit = inPage("AXLink", "Archive")
        try asks("key", ["keys": "e"], "e on a named link")
        for k in ["tab", "shift+tab", "down", "escape"] { try runs("key", ["keys": k], "\(k) on a named row or link") }
        fake.focusedHit = inPage("AXLink", "Next page")
        try runs("key", ["keys": "return"], "Enter on a link named Next page")
        fake.focusedHit = inPage("AXButton", "Next")
        try runs("key", ["keys": "space"], "Space on a button named Next")
        fake.focusedHit = inPage("AXTextField", "Search")
        try runs("type", ["text": "#e"], "typing into a field")
        try runs("key", ["keys": "e"], "a letter key in a field")
        // Outside a page nothing changes.
        try expect(LiveRules.cannotRead(tool: "key", category: .general, webApp: false, hit: nil, drop: nil, dropInPage: false, keys: "e",
                                        focused: HitInfo(role: "AXRow", title: "Row", pid: 1, bundleID: "com.apple.TextEdit")) == nil,
                   "a key on a row in an app that is not a browser is judged as before")
        let lines = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }.flatMap {
            ((try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8)) ?? "").split(separator: "\n")
        }
        try expect(lines.filter { $0.contains("waiting_for_person:page_key") }.count == asked, "each is counted in the log: \(asked)")
    }
}
