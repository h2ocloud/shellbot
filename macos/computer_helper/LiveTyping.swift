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
    /// The input source could not be put back: the person has to be told.
    var sourceLeft = false

    /// For the reply and the audit log.
    var facts: [String: Any] {
        var f: [String: Any] = ["via": via, "typed": typed.rawValue]
        if sourceLeft { f["input_source"] = "not_put_back" }
        return f
    }

    /// A background set text that reads back as something else: it was set, so never again unseen.
    static let unsureSet = TypingResult(error: nil, via: "set_value", typed: .unsure)

    /// The same facts at the end of a log line, from a reply's result.
    static func logged(_ facts: [String: Any]?) -> String {
        ["via", "typed", "input_source"].compactMap { k in (facts?[k] as? String).map { ":\(k)=\($0)" } }.joined()
    }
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
    /// The person is typing right now (LiveRules.personTyping).
    var busy: Bool { get }
    /// Plain keys instead of the input method, and back again. False: it did not work.
    func toPlain() -> Bool
    func putBack() -> Bool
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
    /// What cannot be read gets this long for its events before the input method is back.
    static let unreadWait: TimeInterval = 0.4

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

    /// A character AppKit reads as a command when it starts an event, dropping the rest of the event (measured 12/23 off screen: Tab,
    /// back-tab, backspace, Escape, Delete, the arrow and function keys; some other controls go in as text either way). A step's text
    /// brings only Tab here now (`type` refuses the others: LiveRules.typable); the rest stays as a second guard.
    static func leadsAlone(_ ch: Character) -> Bool {
        guard let s = ch.unicodeScalars.first else { return false }
        return s.properties.generalCategory == .control || (0xF700...0xF8FF).contains(s.value)
    }

    /// The text of each pair of key events: 16 UTF-16 units, one more to finish a character (never more than 17, as ever).
    /// A line break goes alone: AppKit makes an event that starts with one Return alone and drops the rest of it, and of two in one
    /// event it keeps one (measured 12/23 off screen). "\r\n" is one line break and one Return. What follows a break starts an event,
    /// so a Tab there (or any `leadsAlone` character at the start of an event) goes alone too; inside an event it stays text, as ever.
    /// A character (a surrogate pair, a letter and its combining marks, an emoji sequence) stays in one event; only one longer than
    /// 17 units is cut, between its scalars.
    static func chunks(_ text: String) -> [[UInt16]] {
        var out: [[UInt16]] = [], chunk: [UInt16] = []
        func close() { if !chunk.isEmpty { out.append(chunk); chunk = [] } }
        for ch in text {
            let units = Array(ch.utf16)
            if ch.unicodeScalars.contains(where: LiveRules.isBreak) {
                close()
                out.append(units)
                continue
            }
            if chunk.count >= 16 || chunk.count + units.count > 17 { close() }
            if units.count <= 17 {
                if chunk.isEmpty && leadsAlone(ch) { out.append(units) } else { chunk += units }
                continue
            }
            for s in ch.unicodeScalars {
                if chunk.count + s.utf16.count > 16 { close() }
                chunk += s.utf16
            }
        }
        close()
        return out
    }

    /// Key events, as long as the session runs and the focus stays where it was when the step began. The check comes before each pair.
    static func keys(_ text: String, hands: TypingHands) -> String? {
        for (n, chunk) in chunks(text).enumerated() {
            guard !hands.stopped, hands.sameFocus() else { return n == 0 ? "screen_changed" : "typing_stopped" }
            hands.post(chunk)
            hands.pause(chunkGap)
        }
        return nil
    }

    /// `web`: a page takes nothing put in directly, and its scripts listen to keys only (an editor, a chat box).
    static func run(_ text: String, web: Bool, hands: TypingHands) -> TypingResult {
        let before = hands.field()
        if hands.plainLayout {
            if let e = keys(text, hands: hands) { return TypingResult(error: e, via: "keys") }
            let typed = settle(before: before, typed: text, hands: hands)
            return TypingResult(error: typed == .notInField ? "not_typed" : nil, via: "keys", typed: typed)
        }
        // 12/17: with Zhuyin on, every chunk became Zhuyin letters and nothing reached the document.
        guard hands.hasFocus else { return TypingResult(error: "input_method", via: "insert", typed: .notInField) }
        // One way in only, where a second try could not tell whether the first one worked: pages, and password fields.
        if !web, before?.secure != true, hands.insert(text) {
            switch settle(before: before, typed: text, hands: hands) {
            case .inField: return TypingResult(error: nil, via: "insert", typed: .inField)
            case .unsure: return TypingResult(error: "typing_unsure", via: "insert", typed: .unsure)
            case .notInField: break
            }
        }
        return switched(text, before: before, hands: hands)
    }

    /// The input method is put aside for this one text: key events then carry it as it is, in every kind of field.
    private static func switched(_ text: String, before: FieldText?, hands: TypingHands) -> TypingResult {
        var r = TypingResult(error: nil, via: "switched", typed: .notInField)
        if hands.busy || hands.stopped || !hands.sameFocus() {
            r.error = hands.busy ? "person_active" : "screen_changed"
            return r
        }
        guard hands.toPlain() else {
            // It may have switched and could not tell: then this is where it is said that the person's own is not back.
            r.error = "input_method"
            r.sourceLeft = !hands.putBack()
            return r
        }
        r.error = keys(text, hands: hands)
        // The app reads the events in its own time: back only once the text is there, or the wait is over.
        if r.error != "screen_changed" {
            let typed = settle(before: before, typed: text, hands: hands)
            if before == nil { hands.pause(unreadWait) }
            r.typed = r.error == nil ? typed : .unsure
        }
        r.sourceLeft = !hands.putBack()
        if r.error == nil { r.error = [.inField: nil, .notInField: "not_typed", .unsure: "typing_unsure"][r.typed] ?? nil }
        return r
    }
}

/// The computer's input source. A test fakes it.
protocol SourceControl {
    func current() -> String?
    /// The keyboard layout macOS itself falls back to.
    func plain() -> String?
    func select(_ id: String)
}

final class SystemSources: SourceControl {
    /// HIToolbox wants the main thread. When that is busy for a second the answer is nil, and a change that is late does not happen.
    private func onMain<T>(_ body: @escaping () -> T?) -> T? {
        if Thread.isMainThread { return body() }
        let lock = NSLock(), done = DispatchSemaphore(value: 0)
        var out: T?, late = false
        DispatchQueue.main.async {
            lock.lock()
            if !late { out = body() }
            lock.unlock()
            done.signal()
        }
        if done.wait(timeout: .now() + 1) == .timedOut { lock.lock(); late = true; lock.unlock() }
        return out
    }

    private static func id(_ s: TISInputSource?) -> String? {
        guard let s = s, let raw = TISGetInputSourceProperty(s, kTISPropertyInputSourceID) else { return nil }
        return Unmanaged<CFString>.fromOpaque(raw).takeUnretainedValue() as String
    }

    func current() -> String? { onMain { SystemSources.id(TISCopyCurrentKeyboardInputSource()?.takeRetainedValue()) } }
    func plain() -> String? { onMain { SystemSources.id(TISCopyCurrentASCIICapableKeyboardLayoutInputSource()?.takeRetainedValue()) } }

    func select(_ id: String) {
        _ = onMain { () -> Bool? in
            let found = TISCreateInputSourceList([kTISPropertyInputSourceID as String: id] as CFDictionary, false)?.takeRetainedValue() as? [TISInputSource]
            return found?.first.map { TISSelectInputSource($0) == noErr }
        }
    }
}

/// Plain keys for the time of one text, then the person's input source again. What was on is written to a file first (two names and the
/// time): after a crash the next helper puts it back, and ShellBot starts one for that. A source the person chose meanwhile stays.
final class PlainKeys {
    struct Held: Codable, Equatable {
        let was: String
        let plain: String
        let at: TimeInterval
    }

    /// A note older than this says nothing about what the person wants now.
    static let noteLasts: TimeInterval = 600

    private let control: SourceControl
    private let file: String
    private let now: () -> TimeInterval
    private let pause: (TimeInterval) -> Void
    private let lock = NSLock()
    private var held: Held?

    init(control: SourceControl = SystemSources(), file: String = Paths.inputSource, now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 },
         pause: @escaping (TimeInterval) -> Void = { usleep(UInt32($0 * 1_000_000)) }) {
        self.control = control
        self.file = file
        self.now = now
        self.pause = pause
    }

    func begin() -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard back(), let was = control.current(), let plain = control.plain(), was != plain else { return false }
        held = Held(was: was, plain: plain, at: now())
        guard save() else { held = nil; return false }
        control.select(plain)
        if control.current() == plain { return true }
        _ = back()
        return false
    }

    /// Still what the helper chose: false once the person changed it.
    var ours: Bool { lock.lock(); defer { lock.unlock() }; return held != nil && control.current() == held?.plain }

    /// True when the person's input source is on again (or nothing was switched).
    @discardableResult
    func putBack() -> Bool { lock.lock(); defer { lock.unlock() }; return back() }

    /// At start-up: what a helper that crashed left switched.
    func recover() {
        lock.lock(); defer { lock.unlock() }
        guard let data = FileManager.default.contents(atPath: file) else { return }
        held = (try? JSONDecoder().decode(Held.self, from: data)).flatMap { abs(now() - $0.at) <= PlainKeys.noteLasts ? $0 : nil }
        if held == nil { save() } else { _ = back() }
    }

    private func back() -> Bool {
        guard let h = held else { return true }
        for _ in 0..<3 {
            guard let on = control.current() else { pause(0.05); continue }
            if on != h.plain {
                held = nil
                save()
                return true
            }
            control.select(h.was)
            // Right after the change the first key still goes past the input method (measured: gone after 50 ms).
            pause(0.06)
        }
        // An answer that does not come is not "it is back": the note stays, and the end of the session or the next helper tries again.
        guard let on = control.current(), on != h.plain else { return false }
        held = nil
        save()
        return true
    }

    @discardableResult
    private func save() -> Bool {
        guard let h = held, let data = try? JSONEncoder().encode(h) else { unlink(file); return true }
        return FileManager.default.createFile(atPath: file, contents: data, attributes: [.posixPermissions: 0o600])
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
    private let person: () -> Bool
    private let keeper: PlainKeys
    private var switchedNow = false
    private let source = CGEventSource(stateID: .combinedSessionState)

    /// `readable`: not in a terminal, whose text area holds the whole window's text and shows no password that is typed.
    init(readable: Bool, source keeper: PlainKeys, send: @escaping (CGEvent?) -> Void, running: @escaping () -> Bool, busy: @escaping () -> Bool) {
        let el = RealLiveBackend.focusedElement()
        element = el
        pid = NSWorkspace.shared.frontmostApplication?.processIdentifier
        role = el.map { RealLiveBackend.string($0, kAXRoleAttribute) } ?? ""
        secure = el.map { RealLiveBackend.string($0, kAXSubroleAttribute) == "AXSecureTextField" } ?? false
        origin = el.flatMap { RealLiveBackend.frame($0)?.origin }
        self.readable = readable
        self.send = send
        self.running = running
        self.keeper = keeper
        person = busy
    }

    var plainLayout: Bool { LiveRules.keysTypeAsIs(inputSourceType: RealLiveBackend.inputSourceType()) }
    var hasFocus: Bool { element != nil }
    var busy: Bool { person() }
    /// While the input method is put aside: also when the person chose another one meanwhile.
    var stopped: Bool { !running() || (switchedNow && !keeper.ours) }

    func toPlain() -> Bool {
        switchedNow = keeper.begin()
        return switchedNow
    }

    func putBack() -> Bool {
        switchedNow = false
        return keeper.putBack()
    }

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
