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
        let text = String(decoding: chunk, as: UTF16.self)
        posts.append(text)
        if !deaf { content += text }
        if let n = stopsAfter, posts.count >= n { stopped = true }
    }
    func pause(_ seconds: TimeInterval) {
        time += seconds
        for c in coming where c.at <= time { content = c.text.isEmpty ? "" : content + c.text }
        coming.removeAll { $0.at <= time }
    }
    func clock() -> TimeInterval { time }
}

extension SelfTest {
    static let typingTests: [(String, () throws -> Void)] = [
        ("test_text_put_into_a_field_is_read_back_before_it_counts_as_typed", testTypingIsReadBack),
        ("test_typing_stops_when_the_focus_moves_or_the_session_ends", testTypingStops),
        ("test_what_a_password_field_tells_is_one_word", testTypingIntoAPassword),
        ("test_a_step_that_typed_nothing_never_says_done", testTypingInReplyAndLog),
    ]

    private static func type(_ text: String, _ set: (FakeHands) -> Void) -> (TypingResult, FakeHands) {
        let h = FakeHands()
        set(h)
        return (Typing.run(text, hands: h), h)
    }

    static func testTypingIsReadBack() throws {
        func want(_ what: String, _ got: TypingResult, _ error: String?, _ via: String, _ typed: Typed) throws {
            try expect(got == TypingResult(error: error, via: via, typed: typed), "\(what): \(got)")
        }
        try want("an input method, a field that takes it", type("value 1") { $0.plainLayout = false }.0, nil, "insert", .inField)
        // Chrome 159: no error, and nothing in the field (measured 12/23; "done" was wrong)
        try want("an input method, a page's field that drops it", type("value 1") { $0.plainLayout = false; $0.kind = .chrome }.0, "input_method", "insert", .notInField)
        try want("a field that refuses it", type("value 1") { $0.plainLayout = false; $0.kind = .refuses }.0, "input_method", "insert", .notInField)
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
        let (taken, _) = type("pass word") { $0.secure = true; $0.plainLayout = false }
        try expect(taken == TypingResult(error: nil, via: "insert", typed: .inField), "more dots: \(taken)")
        let (dropped, _) = type("pass word") { $0.secure = true; $0.plainLayout = false; $0.kind = .chrome }
        try expect(dropped == TypingResult(error: "typing_unsure", via: "insert", typed: .unsure), "no more dots: \(dropped)")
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
        let r = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: callerIn(paneA))
        try expect(!r.ok && r.status == "input_method" && r.result?["typed"] as? String == "not_in_field", "dropped: \(r.status) \(String(describing: r.result))")
        try expect(log().contains("refused:input_method:via=insert:typed=not_in_field"), "the log: \(log().suffix(300))")
        fake.hands.secure = true
        fake.hands.kind = .native
        let s = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: callerIn(paneA))
        try expect(s.status == "done" && s.result?["typed"] as? String == "in_field", "into a password field: \(s.status)")
        // a step the person allowed
        fake.hands.secure = false
        fake.hands.kind = .chrome
        fake.hands.content = ""
        let pi = callerIn(paneB, ai: .pi)
        rig.grantLive(pi, live: fake)
        _ = rig.lookSeq(pi)
        let p = rig.broker.handle(line: req("type", ["text": "zebra 1"]), caller: pi)
        guard let id = p.result?["approval_id"] as? String else { throw TestFailure(message: "no step: \(p.status)") }
        rig.services.results[id]?(.allow(foreground: false))
        let w = rig.settle(pi, id)
        try expect(!w.ok && w.status == "input_method", "allowed, and nothing arrived: \(w.status)")
        try expect(log().contains("approved:failed:input_method:via=insert:typed=not_in_field"), "the panel's line: \(log().suffix(300))")
        try expect(!log().contains("zebra") && !log().contains("•"), "never the text, never the dots")
    }
}
