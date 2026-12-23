import AppKit
import Carbon

// Typing, and telling whether the text arrived. "done" used to mean only that no call failed. Chrome (159, measured in every kind of
// field) takes text put into a page's field without an error and drops it: the page has nothing and hears nothing. So the field is read
// before and after. What leaves the helper about that is one of three words, never the text, a password's length or a piece of either.

enum Typed: String {
    case inField = "in_field"
    /// Certain: the field was readable all along and never changed.
    case notInField = "not_in_field"
    /// It cannot be read, or it holds something else than expected. Never a reason to type again: that could put the text in twice.
    case unsure
}

/// What a field holds, for the comparison only: never logged, never sent.
struct FieldText: Equatable {
    let text: String
    let secure: Bool
}

struct TypingResult: Equatable {
    var error: String?
    var via: String
    var typed: Typed = .unsure

    /// For the reply and the audit log.
    var facts: [String: Any] { ["via": via, "typed": typed.rawValue] }
}

/// Carries the result from the backend to the broker, for this one step.
final class TypingNote: Equatable {
    var result: TypingResult?
    static func == (_: TypingNote, _: TypingNote) -> Bool { true }
}

/// What typing needs from the computer. A test fakes it.
protocol TypingHands: AnyObject {
    /// Key events carry text as it is (no input method).
    var plainLayout: Bool { get }
    /// The front app's focus could be read when the step began.
    var hasFocus: Bool { get }
    /// What that element holds now; nil when it is no text field, or cannot be read.
    func field() -> FieldText?
    /// Focus and front app are still the same.
    func sameFocus() -> Bool
    /// The session ended (the stop key, the time, the red bar).
    var stopped: Bool { get }
    /// Puts the text in at the caret without key events. False: the field does not take it, nothing was done.
    func insert(_ text: String) -> Bool
    /// One pair of key events.
    func post(_ chunk: [UInt16])
    func pause(_ seconds: TimeInterval)
    func clock() -> TimeInterval
}

enum Typing {
    static let fields = LiveRules.oneLineFields.union(["AXTextArea"])
    /// Text shows up late: in Chrome 159 within 0.17 s of the last key (12 of 12 fields and texts).
    static let wait: TimeInterval = 0.8
    static let gap: TimeInterval = 0.04
    static let longest = 200_000
    static let chunkGap: TimeInterval = 0.012

    /// The same text as fields give it back: a page's editor has no-break spaces, line breaks come in three kinds.
    static func plain(_ s: String) -> String {
        s.replacingOccurrences(of: "\u{00A0}", with: " ").replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
    }

    private static func count(_ part: String, in whole: String) -> Int { whole.components(separatedBy: part).count - 1 }

    /// One comparison.
    static func check(before: FieldText?, now: FieldText?, typed: String) -> Typed {
        guard let b = before, let a = now, b.secure == a.secure, b.text.count <= longest, a.text.count <= longest else { return .unsure }
        // A password field gives back dots: more of them, or it cannot be told.
        if b.secure { return a.text.count > b.text.count ? .inField : .unsure }
        let t = plain(typed), was = plain(b.text), holds = plain(a.text)
        if was == holds {
            // The same text may have replaced itself, and a line break or a tab may have sent the text off and emptied the field.
            return was.contains(t) || LiveRules.typesEnter(typed) || LiveRules.typesOnward(typed) ? .unsure : .notInField
        }
        return count(t, in: holds) > count(t, in: was) ? .inField : .unsure
    }

    /// Reads until the text is there, at most `wait`. A field that changed on the way and changed back is not "not in the field".
    static func settle(before: FieldText?, typed: String, hands: TypingHands) -> Typed {
        guard before != nil else { return .unsure }
        let start = hands.clock()
        var moved = false
        while true {
            let now = hands.field()
            let verdict = check(before: before, now: now, typed: typed)
            if verdict == .inField { return verdict }
            if now != before { moved = true }
            if hands.clock() - start >= wait { return verdict == .notInField && moved ? .unsure : verdict }
            hands.pause(gap)
        }
    }

    static func chunks(_ text: String) -> [[UInt16]] {
        let units = Array(text.utf16)
        var out: [[UInt16]] = [], i = 0
        while i < units.count {
            var chunk = Array(units[i..<min(i + 16, units.count)])
            // Never split a surrogate pair across two events.
            if let last = chunk.last, UTF16.isLeadSurrogate(last), i + chunk.count < units.count { chunk.append(units[i + chunk.count]) }
            out.append(chunk)
            i += chunk.count
        }
        return out
    }

    /// Key events, as long as the session runs and the focus stays where it was when the step began.
    static func keys(_ text: String, hands: TypingHands) -> String? {
        for (n, chunk) in chunks(text).enumerated() {
            guard !hands.stopped, hands.sameFocus() else { return n == 0 ? "screen_changed" : "typing_stopped" }
            hands.post(chunk)
            hands.pause(chunkGap)
        }
        return nil
    }

    static func run(_ text: String, hands: TypingHands) -> TypingResult {
        let before = hands.field()
        if hands.plainLayout {
            if let e = keys(text, hands: hands) { return TypingResult(error: e, via: "keys") }
            let typed = settle(before: before, typed: text, hands: hands)
            return TypingResult(error: typed == .notInField ? "not_typed" : nil, via: "keys", typed: typed)
        }
        // 12/17: with Zhuyin on, every chunk became Zhuyin letters and nothing reached the document.
        guard hands.hasFocus, hands.insert(text) else { return TypingResult(error: "input_method", via: "insert", typed: .notInField) }
        let typed = settle(before: before, typed: text, hands: hands)
        let error: [Typed: String] = [.notInField: "input_method", .unsure: "typing_unsure"]
        return TypingResult(error: error[typed], via: "insert", typed: typed)
    }
}

/// The real ones, for one step: the element that has the focus when the step begins is the one that is read, whatever has it later.
final class RealTypingHands: TypingHands {
    private let element: AXUIElement?
    private let pid: pid_t?
    private let role: String
    private let secure: Bool
    private let origin: CGPoint?
    private let readable: Bool
    private let send: (CGEvent?) -> Void
    private let running: () -> Bool
    private let source = CGEventSource(stateID: .combinedSessionState)

    /// `readable`: not in a terminal, whose text area holds the whole window's text and shows no password that is typed.
    init(readable: Bool, send: @escaping (CGEvent?) -> Void, running: @escaping () -> Bool) {
        let el = RealLiveBackend.focusedElement()
        element = el
        pid = NSWorkspace.shared.frontmostApplication?.processIdentifier
        role = el.map { RealLiveBackend.string($0, kAXRoleAttribute) } ?? ""
        secure = el.map { RealLiveBackend.string($0, kAXSubroleAttribute) == "AXSecureTextField" } ?? false
        origin = el.flatMap { RealLiveBackend.frame($0)?.origin }
        self.readable = readable
        self.send = send
        self.running = running
    }

    var plainLayout: Bool { LiveRules.keysTypeAsIs(inputSourceType: RealLiveBackend.inputSourceType()) }
    var hasFocus: Bool { element != nil }
    var stopped: Bool { !running() }

    func field() -> FieldText? {
        guard readable, Typing.fields.contains(role), let el = element, let s = RealLiveBackend.attr(el, kAXValueAttribute) as? String else { return nil }
        return FieldText(text: s, secure: secure)
    }

    func sameFocus() -> Bool {
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier == pid else { return false }
        guard let was = element else { return true }
        guard let now = RealLiveBackend.focusedElement() else { return false }
        return CFEqual(was, now) || (RealLiveBackend.string(now, kAXRoleAttribute) == role && origin != nil && RealLiveBackend.frame(now)?.origin == origin)
    }

    func insert(_ text: String) -> Bool {
        guard let el = element else { return false }
        var settable = DarwinBoolean(false)
        return AXUIElementIsAttributeSettable(el, kAXSelectedTextAttribute as CFString, &settable) == .success && settable.boolValue
            && AXUIElementSetAttributeValue(el, kAXSelectedTextAttribute as CFString, text as CFString) == .success
    }

    func post(_ chunk: [UInt16]) {
        for down in [true, false] {
            let e = CGEvent(keyboardEventSource: source, virtualKey: 0, keyDown: down)
            chunk.withUnsafeBufferPointer { e?.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: $0.baseAddress) }
            send(e)
        }
    }

    func pause(_ seconds: TimeInterval) { usleep(UInt32(max(0, seconds) * 1_000_000)) }
    func clock() -> TimeInterval { ProcessInfo.processInfo.systemUptime }
}
