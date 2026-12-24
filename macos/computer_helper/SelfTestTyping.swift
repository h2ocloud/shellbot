import Foundation

// Unit tests of typing (LiveTyping.swift). Built only into the SELFTEST helper, with SelfTest.swift.

/// A field, as the front app would have it. Time is made up: `pause` moves it on.
final class FakeHands: TypingHands {
    enum Field { case native, chrome, refuses, late(TimeInterval), cleared }
    var kind = Field.native
    var readable = true, secure = false
    var content = ""
    var plainLayout = true
    var hasFocus = true
    var stopped = false
    /// After this many key events the focus is elsewhere, or the session is over.
    var movesAfter: Int?, stopsAfter: Int?
    /// The app swallows key events too.
    var deaf = false
    /// The last key the person pressed, the helper's own last event, the answer to this step: the real rule decides.
    var sinceKey: TimeInterval = 1e9, sinceOwnPost: TimeInterval = 1e9, sinceAnswer: TimeInterval?
    var busy: Bool { LiveRules.personTyping(secondsSinceKey: sinceKey, secondsSinceOwnPost: sinceOwnPost, secondsSinceAnswer: sinceAnswer) }
    /// Switching to plain keys does not work; getting back does not.
    var staysOn = false, staysOff = false
    /// It switches, but what is on cannot be read afterwards.
    var unsureOfPlain = false
    private(set) var switched = false
    /// What was done, in order, and when the input method was back.
    private(set) var steps: [String] = []
    private(set) var backAt: TimeInterval?
    private(set) var posts: [String] = []
    private(set) var inserts = 0
    private var time: TimeInterval = 100
    private var coming: [(at: TimeInterval, text: String)] = []

    func field() -> FieldText? {
        guard readable else { return nil }
        return FieldText(text: secure ? String(repeating: "•", count: content.count) : content, secure: secure)
    }
    func sameFocus() -> Bool { movesAfter.map { posts.count < $0 } ?? true }
    func insert(_ text: String) -> Bool {
        inserts += 1
        switch kind {
        case .refuses: return false
        case .chrome: return true
        case .native: content += text
        case .late(let s): coming.append((time + s, text))
        case .cleared:      // it shows something else for a moment and is empty again
            content += "…"
            coming.append((time + 0.1, ""))
        }
        return true
    }
    func post(_ chunk: [UInt16]) {
        var text = String(decoding: chunk, as: UTF16.self)
        posts.append(text)
        steps.append("keys")
        // AppKit (measured 12/23 off screen): an event that starts with a line break is Return alone, one that starts with a Tab is Tab
        // alone, and the rest of it is dropped.
        if let first = text.first, first.unicodeScalars.first.map({ [0x03, 0x09, 0x0A, 0x0D].contains($0.value) }) == true { text = String(first) }
        // an input method makes its own letters of it
        if !deaf { content += plainLayout || switched ? text : "ㄨ" }
        if let n = stopsAfter, posts.count >= n { stopped = true }
    }
    func pause(_ seconds: TimeInterval) {
        time += seconds
        for c in coming where c.at <= time { content = c.text.isEmpty ? "" : content + c.text }
        coming.removeAll { $0.at <= time }
    }
    func clock() -> TimeInterval { time }
    func toPlain() -> Bool {
        guard !staysOn else { return false }
        if unsureOfPlain { switched = true; return false }
        steps.append("plain")
        switched = true
        return true
    }
    func putBack() -> Bool {
        steps.append("back")
        backAt = time
        guard !staysOff else { return false }
        switched = false
        return true
    }
}

extension SelfTest {
    static let typingTests: [(String, () throws -> Void)] = [
        ("test_text_put_into_a_field_is_read_back_before_it_counts_as_typed", testTypingIsReadBack),
        ("test_typing_stops_when_the_focus_moves_or_the_session_ends", testTypingStops),
        ("test_what_a_password_field_tells_is_one_word", testTypingIntoAPassword),
        ("test_a_step_that_typed_nothing_never_says_done", testTypingInReplyAndLog),
        ("test_past_an_input_method_a_page_gets_plain_keys_and_the_input_method_comes_back", testTypingSwitched),
        ("test_the_input_method_comes_back_on_every_way_out", testTypingAlwaysSwitchesBack),
        ("test_text_is_never_typed_a_second_time_unless_the_first_is_known_to_be_lost", testTypingNeverTwice),
        ("test_the_input_source_is_put_back_after_a_crash_and_the_persons_own_choice_stays", testPlainKeys),
        ("test_a_line_break_past_an_input_method_asks_as_ever", testTypingLineBreakAsks),
        ("test_text_the_person_just_allowed_is_typed_although_the_mouse_was_used_a_moment_ago", testTypingRightAfterAllow),
        ("test_a_line_break_is_a_key_event_of_its_own_and_no_character_is_cut_in_two", testTypingChunks),
        ("test_nothing_after_a_line_break_is_lost_where_an_event_begins", testTypingLineBreakAtEventStart),
    ]

    private static func type(_ text: String, web: Bool = false, _ set: (FakeHands) -> Void) -> (TypingResult, FakeHands) {
        let h = FakeHands()
        set(h)
        return (Typing.run(text, web: web, hands: h), h)
    }

    static func testTypingIsReadBack() throws {
        func want(_ what: String, _ got: TypingResult, _ error: String?, _ via: String, _ typed: Typed) throws {
            try expect(got == TypingResult(error: error, via: via, typed: typed), "\(what): \(got)")
        }
        try want("an input method, a field that takes it", type("value 1") { $0.plainLayout = false }.0, nil, "insert", .inField)
        // Chrome 159: no error, and nothing in the field (measured 12/23; "done" was wrong)
        try want("the same, and plain keys cannot be had", type("value 1") { $0.plainLayout = false; $0.kind = .chrome; $0.staysOn = true }.0, "input_method", "switched", .notInField)
        for back in [true, false] {
            let (r, h) = type("value 1") { $0.plainLayout = false; $0.kind = .chrome; $0.unsureOfPlain = true; $0.staysOff = !back }
            try expect(r.error == "input_method" && h.posts.isEmpty && r.sourceLeft == !back, "it switched but could not tell, back \(back): \(r)")
        }
        try want("a field that refuses it, no plain keys", type("value 1") { $0.plainLayout = false; $0.kind = .refuses; $0.staysOn = true }.0, "input_method", "switched", .notInField)
        try want("no focus to be read", type("value 1") { $0.plainLayout = false; $0.hasFocus = false }.0, "input_method", "insert", .notInField)
        try want("the text comes 0.5 s later", type("value 1") { $0.plainLayout = false; $0.kind = .late(0.5) }.0, nil, "insert", .inField)
        try want("a field that cannot be read", type("value 1") { $0.plainLayout = false; $0.readable = false }.0, "typing_unsure", "insert", .unsure)
        // never "not in the field" unless that is certain: whoever reads it may type again
        try want("taken and gone again", type("value 1") { $0.plainLayout = false; $0.kind = .cleared }.0, "typing_unsure", "insert", .unsure)
        try want("the same text was there", type("value 1") { $0.plainLayout = false; $0.kind = .chrome; $0.content = "a value 1" }.0, "typing_unsure", "insert", .unsure)
        try want("a line break may have sent it off", type("hi\n") { $0.plainLayout = false; $0.kind = .chrome }.0, "typing_unsure", "insert", .unsure)
        try want("keys", type("value 1") { $0.content = "old " }.0, nil, "keys", .inField)
        try want("the same text a second time", type("ab") { $0.content = "ab" }.0, nil, "keys", .inField)
        try want("keys that never arrive", type("value 1") { $0.deaf = true }.0, "not_typed", "keys", .notInField)
        try want("keys into something that cannot be read", type("value 1") { $0.readable = false }.0, nil, "keys", .unsure)
        try expect(Typing.check(before: FieldText(text: "", secure: false), now: FieldText(text: "a\u{00A0}b\nc", secure: false), typed: "a b\r\nc") == .inField,
                   "no-break spaces and other line breaks are the same text")
        try expect(Typing.check(before: FieldText(text: "", secure: false), now: FieldText(text: "(02) 1234", secure: false), typed: "021234") == .unsure, "a field that rewrites it")
    }

    static func testTypingStops() throws {
        let long = String(repeating: "abcdefgh", count: 8)     // four pairs of key events
        let (moved, h) = type(long) { $0.movesAfter = 2 }
        try expect(moved.error == "typing_stopped" && h.posts.count == 2, "the focus moved after two: \(moved), \(h.posts.count)")
        let (first, h2) = type(long) { $0.movesAfter = 0 }
        try expect(first.error == "screen_changed" && h2.posts.isEmpty, "it had moved before the first: \(first), \(h2.posts.count)")
        let (over, h3) = type(long) { $0.stopsAfter = 1 }
        try expect(over.error == "typing_stopped" && h3.posts.count == 1, "the session ended: \(over), \(h3.posts.count)")
        let all = type(long) { _ in }
        try expect(all.0.error == nil && all.1.content == long, "undisturbed it is complete")
        try expect(Typing.chunks(String(repeating: "a", count: 15) + "😀b").map { $0.count } == [17, 1], "a pair is never split")
    }

    static func testTypingIntoAPassword() throws {
        let (taken, h) = type("pass word") { $0.secure = true; $0.plainLayout = false }
        try expect(taken == TypingResult(error: nil, via: "switched", typed: .inField) && h.inserts == 0 && !h.switched, "more dots, one way in only: \(taken)")
        let (dropped, h2) = type("pass word") { $0.secure = true; $0.plainLayout = false; $0.deaf = true }
        try expect(dropped == TypingResult(error: "typing_unsure", via: "switched", typed: .unsure) && h2.posts.count == 1, "no more dots: \(dropped)")
        try expect(Set(taken.facts.keys) == ["via", "typed"], "nothing else is told")
    }

    static func testTypingInReplyAndLog() throws {
        let dir = testDir("typed")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        func log() -> String {
            (((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }.first)
                .flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        }
        rig.grantLive(callerIn(paneA), live: fake)
        _ = rig.lookSeq(callerIn(paneA))
        fake.keysOK = false
        fake.hands.kind = .chrome
        fake.hands.staysOn = true
        let r = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: callerIn(paneA))
        try expect(!r.ok && r.status == "input_method" && r.result?["typed"] as? String == "not_in_field", "dropped: \(r.status) \(String(describing: r.result))")
        try expect(log().contains("refused:input_method:via=switched:typed=not_in_field"), "the log: \(log().suffix(300))")
        fake.hands.secure = true
        fake.hands.staysOn = false
        let s = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: callerIn(paneA))
        try expect(s.status == "done" && s.result?["typed"] as? String == "in_field", "into a password field: \(s.status)")
        // a step the person allowed
        fake.hands.secure = false
        fake.hands.staysOn = true
        fake.hands.content = ""
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        _ = rig.lookSeq(pi)
        let p = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: pi)
        guard let id = p.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(p.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        try expect(!w.ok && w.status == "input_method", "allowed, and nothing arrived: \(w.status)")
        try expect(log().contains("approved:failed:input_method:via=switched:typed=not_in_field"), "the panel's line: \(log().suffix(300))")
        try expect(!log().contains("zebra") && !log().contains("•"), "never the text, never the dots")
    }

    static func testTypingSwitched() throws {
        let text = "value 1 中文字，再長一點才會分成好幾段。"
        let (page, h) = type(text, web: true) { $0.plainLayout = false; $0.kind = .chrome; $0.content = "old " }
        try expect(page == TypingResult(error: nil, via: "switched", typed: .inField) && h.content == "old " + text, "a page: \(page) \(h.content)")
        try expect(h.inserts == 0 && h.steps == ["plain"] + h.posts.map { _ in "keys" } + ["back"] && !h.switched, "in this order: \(h.steps)")
        let (native, h2) = type(text) { $0.plainLayout = false; $0.kind = .refuses }
        try expect(native.error == nil && native.via == "switched" && h2.content == text && !h2.switched, "an app's field that takes nothing put in: \(native)")
        let (plain, h3) = type(text, web: true) { _ in }
        try expect(plain.via == "keys" && h3.steps.allSatisfy { $0 == "keys" }, "no input method: nothing is switched")
        // what cannot be read keeps plain keys long enough for the app to have read them
        let (blind, h4) = type("abc", web: true) { $0.plainLayout = false; $0.readable = false }
        try expect(blind.error == "typing_unsure" && !h4.switched && (h4.backAt ?? 0) >= 100 + Typing.unreadWait, "not readable: \(blind)")
    }

    static func testTypingAlwaysSwitchesBack() throws {
        let long = String(repeating: "abcdefgh", count: 8)
        func out(_ what: String, _ error: String, posts: Int, _ set: @escaping (FakeHands) -> Void) throws {
            let (r, h) = type(long, web: true) { $0.plainLayout = false; set($0) }
            try expect(r.error == error && h.posts.count == posts && !h.switched && h.steps.last == "back", "\(what): \(r) \(h.steps)")
        }
        try out("the focus moved", "typing_stopped", posts: 2) { $0.movesAfter = 2 }
        try out("stopped, or the session ended, or the person chose another input source", "typing_stopped", posts: 1) { $0.stopsAfter = 1 }
        try out("the app swallows it", "not_typed", posts: 4) { $0.deaf = true }
        let (busy, h) = type(long, web: true) { $0.plainLayout = false; $0.sinceKey = 0.3 }
        try expect(busy.error == "person_active" && h.steps.isEmpty, "the person is typing: nothing is touched: \(busy) \(h.steps)")
        let (left, _) = type("abc", web: true) { $0.plainLayout = false; $0.staysOff = true }
        try expect(left.error == nil && left.facts["input_source"] as? String == "not_put_back", "it says when it did not get back: \(left.facts)")
    }

    static func testTypingNeverTwice() throws {
        // known to be lost: once more, with keys
        let (lost, h) = type("value 1") { $0.plainLayout = false; $0.kind = .chrome }
        try expect(lost.error == nil && h.content == "value 1" && h.inserts == 1 && h.posts.count == 1, "lost for certain: \(lost) \(h.content)")
        for (what, set) in [("taken and gone again", { $0.kind = .cleared }), ("the same text was there", { $0.kind = .chrome; $0.content = "value 1" }), ("not readable", { $0.readable = false })] as [(String, (FakeHands) -> Void)] {
            let (r, h) = type("value 1") { $0.plainLayout = false; set($0) }
            try expect(r.error == "typing_unsure" && h.posts.isEmpty && h.steps.isEmpty, "\(what): \(r) \(h.posts)")
        }
    }

    private final class FakeSources: SourceControl {
        var on: String? = "zhuyin"
        /// The main thread is busy: no answer (from now on, or from the next change on).
        var silent = false, goesSilent = false
        var layout: String? = "abc"
        var stuck = false
        var asked: [String] = []
        func current() -> String? { silent ? nil : on }
        func plain() -> String? { layout }
        func select(_ id: String) { asked.append(id); if !stuck { on = id }; if goesSilent { silent = true } }
    }

    static func testPlainKeys() throws {
        let dir = testDir("source"), file = dir + "/input-source"
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        func note() -> Bool { FileManager.default.fileExists(atPath: file) }
        var time: TimeInterval = 1000
        func keeper(_ c: FakeSources) -> PlainKeys { PlainKeys(control: c, file: file, now: { time }, pause: { _ in }) }
        let c = FakeSources()
        let k = keeper(c)
        try expect(k.begin() && c.on == "abc" && k.ours && note(), "plain keys, and a note of what was on")
        let mode = (try? FileManager.default.attributesOfItem(atPath: file)[.posixPermissions] as? Int) ?? 0
        try expect(mode == 0o600, "the note is private: \(mode)")
        try expect(k.putBack() && c.on == "zhuyin" && !note() && !k.ours, "back, and no note")
        // the person chose one meanwhile: theirs
        try expect(k.begin(), "again")
        c.on = "kana"
        try expect(!k.ours && k.putBack() && c.on == "kana" && !note(), "the person's choice stays: \(c.on ?? "-")")
        // a crash: the next helper puts it back
        c.on = "zhuyin"
        try expect(keeper(c).begin() && c.on == "abc" && note(), "a helper that is gone a moment later")
        time += 70
        keeper(c).recover()
        try expect(c.on == "zhuyin" && !note(), "the next one puts it back: \(c.on ?? "-")")
        // a crash long ago: abc may be what the person wants now
        try expect(keeper(c).begin(), "again")
        time += PlainKeys.noteLasts + 1
        c.asked = []
        keeper(c).recover()
        try expect(c.on == "abc" && c.asked.isEmpty && !note(), "an old note changes nothing")
        FileManager.default.createFile(atPath: file, contents: Data("no json".utf8))
        keeper(c).recover()
        try expect(c.asked.isEmpty && !note(), "nor does a broken one")
        // nothing to switch to, or it does not switch
        c.on = "abc"
        try expect(!k.begin() && !note(), "plain already")
        c.on = "zhuyin"; c.stuck = true
        try expect(!k.begin() && !note() && c.on == "zhuyin", "it does not switch: no note stays")
        c.stuck = false
        try expect(k.begin(), "again")
        c.stuck = true
        try expect(!k.putBack() && note(), "it does not get back: said so, and the note stays")
        c.stuck = false
        try expect(k.putBack() && c.on == "zhuyin" && !note(), "the end of the session tries again")
        // it switches and then gives no answer: not begun, and not forgotten either
        c.goesSilent = true
        try expect(!k.begin() && !k.putBack() && note() && c.on == "abc", "plain keys are on, but it cannot tell")
        c.goesSilent = false; c.silent = false
        try expect(k.putBack() && c.on == "zhuyin" && !note(), "and later they are off")
        // no answer is not "it is back"
        try expect(k.begin(), "again")
        c.silent = true
        try expect(!k.putBack() && note() && c.on == "abc", "it cannot be read: not back, and the note stays")
        c.silent = false
        try expect(k.putBack() && c.on == "zhuyin" && !note(), "later it goes back")
    }

    static func testTypingLineBreakAsks() throws {
        for ime in [false, true] {
            let rig = Rig()
            let fake = FakeLive()
            fake.front = RunningApp(name: "Chrome", bundleID: "com.google.Chrome", pid: 321, active: true)
            fake.focusedHit = HitInfo(role: "AXTextArea", title: "Comment", pid: 321, bundleID: "com.google.Chrome")
            fake.keysOK = !ime
            rig.grantFree(callerIn(paneA), live: fake, apps: ["com.google.Chrome"])
            _ = rig.lookSeq(callerIn(paneA))
            let one = rig.broker.handle(line: req("type", ["text": "one line"]), caller: callerIn(paneA))
            try expect(one.status == "done", "one line runs (input method \(ime)): \(one.status)")
            let two = rig.broker.handle(line: req("type", ["text": "one\ntwo"]), caller: callerIn(paneA))
            try expect(two.status == "waiting_for_person" && fake.hands.content == "one line", "a line break asks first (input method \(ime)): \(two.status)")
        }
    }

    /// Allow is a click, and the hand still moves: 0.2 s later the step runs. Every rule here is the real one.
    static func testTypingRightAfterAllow() throws {
        for (what, key, own, answer, want) in [("the person's key just now", 0.3, 1e9, nil, true), ("the helper's own key, then its own click", 0.8, 0.4, nil, false),
                                               ("the helper's own key", 0.3, 0.3, nil, false), ("the person's key after the helper's click", 0.1, 0.6, nil, true),
                                               ("the key that pressed Allow", 0.3, 1e9, 0.2, false), ("a key after the answer", 0.1, 1e9, 0.2, true),
                                               ("a key long ago", 5, 1e9, nil, false)] as [(String, Double, Double, Double?, Bool)] {
            try expect(LiveRules.personTyping(secondsSinceKey: key, secondsSinceOwnPost: own, secondsSinceAnswer: answer) == want, "\(what): want \(want)")
        }
        let dir = testDir("allowed")
        defer { try? FileManager.default.removeItem(atPath: dir) }
        for (what, key, want) in [("a click on Allow", 1e9, "approved"), ("the Return key pressed Allow", 0.5, "approved"), ("a key after the answer", 0, "person_active")] {
            let rig = Rig(log: AuditLog(dir: dir))
            let fake = FakeLive()
            fake.front = RunningApp(name: "Chrome", bundleID: "com.google.Chrome", pid: 321, active: true)
            fake.focusedHit = HitInfo(role: "AXTextField", title: "Password", pid: 321, bundleID: "com.google.Chrome", subrole: "AXSecureTextField")
            fake.keysOK = false
            fake.hands.secure = true
            rig.grantFree(callerIn(paneA), live: fake, apps: ["com.google.Chrome"])
            _ = rig.lookSeq(callerIn(paneA))
            let p = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: callerIn(paneA))
            guard let id = p.result?["approval_id"] as? String else { throw TestFailure(message: "a password asks: \(p.status)") }
            fake.input = 0.1                    // the mouse, just now
            fake.hands.sinceKey = key
            rig.services.results[id]?(.allow(foreground: false))
            let w = rig.settle(callerIn(paneA), id)
            try expect(w.status == want && (fake.hands.content == "zebra 1") == (want == "approved"), "\(what): \(w.status) \(String(describing: w.result))")
        }
        // switched, typed, and it did not get back: the log and the reply to a step that failed both say so
        let rig = Rig(log: AuditLog(dir: dir))
        let fake = FakeLive()
        fake.keysOK = false
        fake.hands.kind = .refuses
        fake.hands.deaf = true
        fake.hands.staysOff = true
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        _ = rig.lookSeq(pi)
        guard let id = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: pi).result?["approval_id"] as? String else { throw TestFailure(message: "no step") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        try expect(w.status == "not_typed" && (w.result?["action"] as? [String: Any])?["input_source"] as? String == "not_put_back", "the reply: \(w.status) \(String(describing: w.result))")
        let log = (((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasSuffix(".jsonl") }.first).flatMap { try? String(contentsOfFile: dir + "/" + $0, encoding: .utf8) } ?? ""
        try expect(log.contains("approved:failed:not_typed:via=switched:typed=not_in_field:input_source=not_put_back"), "the log: \(log.suffix(400))")
    }

    /// Line breaks go one per pair of key events: AppKit makes an event that starts with one Return alone and drops the rest of it,
    /// and of two in one event it keeps one (measured 12/23 off screen). "\r\n" is one line break, and one Return. A character
    /// (a surrogate pair, a letter with its combining marks, an emoji sequence) is never cut in two unless it is too long for one event.
    /// What follows a break starts an event: a Tab there (Tab, Escape, backspace ... at the start of any event) goes alone too, since
    /// AppKit makes such an event that one command and drops the rest; inside an event a Tab stays text, as before.
    static func testTypingChunks() throws {
        let a15 = String(repeating: "a", count: 15), a16 = String(repeating: "a", count: 16)
        let cases: [(String, [String])] = [
            ("abc\ndef", ["abc", "\n", "def"]), ("x\n\nyz", ["x", "\n", "\n", "yz"]), ("\nabc", ["\n", "abc"]),
            (a16 + "\nb", [a16, "\n", "b"]), (a15 + "\nabc", [a15, "\n", "abc"]), ("a\r\nb", ["a", "\r\n", "b"]), ("\r\n", ["\r\n"]),
            (a15 + "\r\nb", [a15, "\r\n", "b"]), ("one\rtwo\u{03}", ["one", "\r", "two", "\u{03}"]),
            (a15 + "e\u{301}x", [a15 + "e\u{301}", "x"]), (a15 + "😀b", [a15 + "😀", "b"]), (a15 + "👩‍💻", [a15, "👩‍💻"]),
            (String(repeating: "abcdefgh", count: 5), [String(repeating: "abcdefgh", count: 2), String(repeating: "abcdefgh", count: 2), "abcdefgh"]),
            ("abc\n\tdef", ["abc", "\n", "\t", "def"]), ("\tabc", ["\t", "abc"]), (a16 + "\tb", [a16, "\t", "b"]), ("a\tb", ["a\tb"]),
            ("x\n\u{1B}y", ["x", "\n", "\u{1B}", "y"]), ("if x:\n\treturn 1\n", ["if x:", "\n", "\t", "return 1", "\n"]),
            ("", []),
        ]
        var bad: [String] = []
        for (text, want) in cases where Typing.chunks(text) != want.map({ Array($0.utf16) }) {
            bad.append("\(String(reflecting: text)) -> \(Typing.chunks(text).map { String(reflecting: String(decoding: $0, as: UTF16.self)) })")
        }
        let more = ["第一行 one\n第二行 two\r\n第三行", a15 + "🇹🇼" + a15 + "👍🏽" + a15, "a" + String(repeating: "\u{301}", count: 30),
                    "\u{85}\u{2028}\u{2029}\u{0B}\u{0C}x", String(repeating: "\n", count: 20),
                    "if x:\n\t\ty = 1\n\tz", a16 + "\u{1B}\u{7F}\u{08}\u{19}\u{F700}x", String(repeating: "中", count: 15) + "\n" + String(repeating: "文", count: 20)]
        for text in cases.map({ $0.0 }) + more {
            let c = Typing.chunks(text), name = String(reflecting: text)
            if c.flatMap({ $0 }) != Array(text.utf16) || c.contains(where: { $0.isEmpty }) { bad.append("lost, added or reordered: \(name)") }
            if c.contains(where: { $0.count > 17 }) { bad.append("more than 17 units in one event: \(name)") }
            for s in c.map({ String(decoding: $0, as: UTF16.self) }) where s.unicodeScalars.contains(where: LiveRules.isBreak) && s.count != 1 {
                bad.append("a line break shares an event: \(name) \(String(reflecting: s))")
            }
            for s in c.map({ String(decoding: $0, as: UTF16.self) }) where s.count != 1 && s.unicodeScalars.first.map({
                [0x08, 0x09, 0x19, 0x1B, 0x7F].contains($0.value) || (0xF700...0xF8FF).contains($0.value) }) == true {
                bad.append("an event starts with a command and goes on: \(name) \(String(reflecting: s))")
            }
            if text.allSatisfy({ $0.utf16.count <= 17 }), c.flatMap({ Array(String(decoding: $0, as: UTF16.self)) }) != Array(text) {
                bad.append("a character cut in two: \(name)")
            }
        }
        try expect(bad.isEmpty, bad.joined(separator: "; "))
    }

    /// The whole text arrives with plain keys and past an input method, wherever a line break or a Tab falls.
    static func testTypingLineBreakAtEventStart() throws {
        let a16 = String(repeating: "a", count: 16)
        var bad: [String] = []
        for text in [a16 + "\nsecond line", a16 + "\n\nyz", a16 + "\r\nnext", "abc\ndef", "x\n\nyz", "abc\n\tdef", a16 + "\tnext"] {
            let (keys, h) = type(text) { _ in }
            if keys != TypingResult(error: nil, via: "keys", typed: .inField) || h.content != text {
                bad.append("plain keys \(String(reflecting: text)): \(keys.error ?? "nil") \(keys.typed) \(String(reflecting: h.content))")
            }
            let (page, h2) = type(text, web: true) { $0.plainLayout = false; $0.kind = .chrome }
            if page != TypingResult(error: nil, via: "switched", typed: .inField) || h2.content != text {
                bad.append("past an input method \(String(reflecting: text)): \(page.error ?? "nil") \(page.typed) \(String(reflecting: h2.content))")
            }
        }
        try expect(bad.isEmpty, bad.joined(separator: "; "))
    }
}
