import AppKit
import ApplicationServices
import Carbon.HIToolbox
import Foundation

// Web pages, and what the helper can read in them.
//
// The rules that ask the person go by the names of buttons and fields. A browser built on Chromium keeps the elements of its
// pages closed until an assistive program asks for them (AXEnhancedUserInterface on the browser): before that, every button of
// a page is one unnamed frame. So the helper asks, during a live session only, and puts it back afterwards (PageNames). What it
// still cannot read at a step, that step asks for (LiveRules.cannotRead).

/// Why a step waits for the person although no rule about names or keys caught it: the helper cannot tell what it would act on.
enum Unreadable: Equatable {
    /// The thing clicked, pressed or dropped on has no name.
    case name
    /// Where the typing or the key goes is not known.
    case focus
    /// An app that shows its window with a built-in Chromium: none of its names can be relied on.
    case app
    /// A key, or typed text, on something in a page that is not a text field (a row, a link): a page can give any key a meaning
    /// of its own (# archives, e deletes), which no name tells.
    case key
}

/// Apps that say they open https links, from Launch Services: a browser that no list names (a new Chromium, a fork) is still
/// one, so its steps ask like any browser's. Counts only for an app no list gives a kind; an extra one only asks more.
final class WebOpeners {
    static let shared = WebOpeners()
    static let refreshSeconds: TimeInterval = 60
    private let lock = NSLock()
    private var ids: Set<String> = []
    private var at: TimeInterval = -.infinity

    func contains(_ id: String) -> Bool {
        lock.lock(); defer { lock.unlock() }
        return ids.contains(id.lowercased())
    }

    /// A test sets the list (and nothing refreshes it until `set(nil)`).
    func set(_ list: Set<String>?) {
        lock.lock(); defer { lock.unlock() }
        ids = Set((list ?? []).map { $0.lowercased() })
        at = list == nil ? -.infinity : .infinity
    }

    func refreshIfStale(now: TimeInterval = ProcessInfo.processInfo.systemUptime) {
        lock.lock()
        let stale = now - at > WebOpeners.refreshSeconds
        lock.unlock()
        guard stale, let url = URL(string: "https://example.com") else { return }
        let found = Set(NSWorkspace.shared.urlsForApplications(toOpen: url).compactMap { Bundle(url: $0)?.bundleIdentifier?.lowercased() })
        lock.lock()
        if at != .infinity { ids = found; at = now }
        lock.unlock()
    }
}

extension LiveRules {
    /// Browsers whose pages are readable without asking (WebKit and Gecko ones).
    static let openBrowsers = ["com.apple.safari", "org.mozilla.", "org.torproject.", "com.kagi.kagimacos", "com.duckduckgo.",
                               "io.gitlab.librewolf", "net.waterfox", "one.ablaze.floorp"]

    /// The one browser whose page buttons were read on a real Mac (12/23, Chrome 159). "Don't ask each step" goes by the names in
    /// a web page only there; in any other browser (Safari, Firefox, Edge, Brave, Arc, Chrome's own Beta and Canary) every step asks.
    static let measuredBrowsers = ["com.google.chrome"]

    static func pageNamesMeasured(bundleID: String?) -> Bool {
        guard let id = bundleID?.lowercased() else { return false }
        return measuredBrowsers.contains(id)
    }

    /// A browser that opens its pages' elements only when asked. Only a listed one: the setting is not put on an app that is a
    /// browser only because it opens https links.
    static func opensOnRequest(bundleID: String?) -> Bool {
        guard let id = bundleID?.lowercased(), listedBrowser(id) else { return false }
        return !openBrowsers.contains { id.hasPrefix($0) }
    }

    /// Apps that are a web page inside (Electron, CEF, NW.js), by a framework they carry, so a new one needs no list. An app that
    /// shows its pages with the system's WebKit (Tauri and the like) carries none and is not told apart: it is judged as any app.
    static let webFrameworks = ["electron framework.framework", "chromium embedded framework.framework", "nwjs framework.framework"]
    static let webApps = ["com.microsoft.teams2"]

    static func isWebApp(bundleID: String?, frameworks: [String]) -> Bool {
        if let id = bundleID?.lowercased(), webApps.contains(id) { return true }
        return frameworks.contains { webFrameworks.contains($0.lowercased()) }
    }

    /// A name says something only with a letter or a digit in it: an icon font's glyph or a lone "×" does not.
    static func isName(_ s: String?) -> Bool { (s ?? "").unicodeScalars.contains { CharacterSet.alphanumerics.contains($0) } }

    /// Nothing there has a name of its own. A field is known by its role; a page's or a window's frame carries the page's title,
    /// which names nothing in it.
    static func nameless(_ h: HitInfo?) -> Bool {
        guard let h = h, !h.unread else { return true }
        if textEntry.contains(h.role) { return false }
        return climbStops.contains(h.role) || !h.names.contains(where: isName)
    }

    /// Keys that look or move and change nothing, wherever they go. Every other key needs a focus the helper can name.
    static func onlyMoves(_ keys: String?, browser: Bool) -> Bool {
        guard let k = keys, let (all, code) = parseCombo(k) else { return false }
        let flags = all.intersection([.maskCommand, .maskShift, .maskControl, .maskAlternate])
        switch Int(code) {
        case kVK_Escape: return flags.isEmpty
        case kVK_LeftArrow, kVK_RightArrow, kVK_UpArrow, kVK_DownArrow, kVK_PageUp, kVK_PageDown, kVK_Home, kVK_End:
            return flags.isSubset(of: [.maskShift])
        case kVK_ANSI_C: return flags == [.maskCommand]
        default: break
        }
        guard browser else { return false }
        if Int(code) == kVK_Tab { return flags.contains(.maskControl) && flags.isSubset(of: [.maskControl, .maskShift]) }
        return flags == [.maskCommand] && [kVK_ANSI_L, kVK_ANSI_T, kVK_ANSI_R, kVK_ANSI_F, kVK_ANSI_A, kVK_ANSI_LeftBracket, kVK_ANSI_RightBracket,
                                          kVK_ANSI_0, kVK_ANSI_1, kVK_ANSI_2, kVK_ANSI_3, kVK_ANSI_4, kVK_ANSI_5, kVK_ANSI_6, kVK_ANSI_7,
                                          kVK_ANSI_8, kVK_ANSI_9, kVK_ANSI_Equal, kVK_ANSI_Minus].contains(Int(code))
    }

    /// Judged at every step from what was read for that step: a page that is still loading, a browser that was just restarted, a
    /// frame of another site. Scrolling and opening an app commit nothing. `dropInPage`: a drag ends in a browser or a web app.
    static func cannotRead(tool: String, category: Category, webApp: Bool, hit: HitInfo?, drop: HitInfo?, dropInPage: Bool,
                           keys: String?, focused: HitInfo?) -> Unreadable? {
        if tool == "scroll" || tool == "open" { return nil }
        if tool == "key" && onlyMoves(keys, browser: category == .browser) { return nil }
        if webApp { return .app }
        if tool == "drag" && dropInPage && nameless(drop) { return .name }
        guard category == .browser else { return nil }
        switch tool {
        case "type", "key":
            if nameless(focused) { return .focus }
            // A text field takes the keys as text. Enter or Space on a button or a link presses it: its name decides. Tab moves on.
            // Anything else on a row, a link or a button can be the page's own shortcut (12/24 review).
            guard let f = focused, !textEntry.contains(f.role) else { return nil }
            if tool == "key", keyPresses(keys) && pressable.contains(f.role) || movesFocus(keys) { return nil }
            return .key
        default: return nameless(hit) ? .name : nil
        }
    }

    /// Tab and Shift+Tab: the focus moves to the next control, nothing is done.
    static func movesFocus(_ keys: String?) -> Bool {
        guard let k = keys, let (all, code) = parseCombo(k), Int(code) == kVK_Tab else { return false }
        return all.intersection([.maskCommand, .maskShift, .maskControl, .maskAlternate]).isSubset(of: [.maskShift])
    }

    /// Chromium answers "what is at this point" from what it last knew there and looks it up only afterwards (measured on
    /// 159: a dialog had just opened over "Cancel", the first answer was still "Cancel", 30 ms later it was "Delete all"). An
    /// answer counts once it came three times in a row; one that never settles is unread, so the step asks.
    static let settleGap: UInt32 = 40_000
    static let settleReads = 8

    static func settled(_ first: HitInfo?, again: () -> HitInfo?) -> HitInfo? {
        var last = first
        var same = 0
        for _ in 0..<settleReads {
            let now = again()
            same = now == last ? same + 1 : 0
            last = now
            if same == 2 { return now }
        }
        last?.unread = true
        return last
    }
}

/// The setting on one browser process. A test fakes it.
protocol PageSwitch {
    /// nil: the process did not answer.
    func isOn(_ pid: Int32) -> Bool?
    func turn(_ on: Bool, _ pid: Int32)
    /// When the process started (0: gone), so a number that was used again is not taken for the same browser.
    func started(_ pid: Int32) -> UInt64
    /// VoiceOver uses the same setting: while it runs, the setting stays as it is.
    var screenReader: Bool { get }
}

final class SystemPageSwitch: PageSwitch {
    private static let name = "AXEnhancedUserInterface" as CFString

    private func app(_ pid: Int32) -> AXUIElement {
        let el = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(el, 0.4)
        return el
    }

    func isOn(_ pid: Int32) -> Bool? {
        var ref: CFTypeRef?
        switch AXUIElementCopyAttributeValue(app(pid), SystemPageSwitch.name, &ref) {
        case .success: return (ref as? Bool) ?? false
        case .noValue, .attributeUnsupported: return false
        default: return nil
        }
    }

    // The returned code is not trusted (some apps report an error and do it all the same): isOn() tells.
    func turn(_ on: Bool, _ pid: Int32) {
        AXUIElementSetAttributeValue(app(pid), SystemPageSwitch.name, (on ? kCFBooleanTrue : kCFBooleanFalse) as CFTypeRef)
    }

    func started(_ pid: Int32) -> UInt64 {
        var info = proc_bsdinfo()
        let size = Int32(MemoryLayout<proc_bsdinfo>.size)
        guard proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, &info, size) == size else { return 0 }
        return info.pbi_start_tvsec * 1_000_000 + info.pbi_start_tvusec
    }

    var screenReader: Bool { NSWorkspace.shared.isVoiceOverEnabled }
}

/// Which browsers the helper opened, and closing them again. Only one that was off is opened, only one it opened is closed. Each
/// is written to a file first (process number and start time, nothing else): after a crash the next helper closes it, and
/// ShellBot starts one for that (computer_shots.py).
final class PageNames {
    struct Held: Codable, Equatable {
        let pid: Int32
        let started: UInt64
    }

    private let control: PageSwitch
    private let file: String
    private let lock = NSLock()
    private var held: [Held] = []
    private var waited: [Held] = []
    private var on = false
    private let retryAfter: TimeInterval

    init(control: PageSwitch = SystemPageSwitch(), file: String = Paths.pageNames, retryAfter: TimeInterval = 2) {
        self.control = control
        self.file = file
        self.retryAfter = retryAfter
    }

    /// A live session is running.
    var active: Bool { lock.lock(); defer { lock.unlock() }; return on }

    func begin() { lock.lock(); on = true; lock.unlock() }

    /// Asks this browser for its pages' elements, if it was not asked already. True: its pages have not been waited for yet.
    func open(_ pid: Int32) -> Bool {
        lock.lock(); defer { lock.unlock() }
        guard on else { return false }
        let one = Held(pid: pid, started: control.started(pid))
        guard one.started != 0, let already = control.isOn(pid) else { return false }
        if !already {
            if !held.contains(one) {
                held.append(one)
                save()
            }
            control.turn(true, pid)
        }
        guard !waited.contains(one) else { return false }
        waited.append(one)
        return true
    }

    /// The last live session ended, or the helper is about to exit: back to how it was, before this returns. A browser that does
    /// not answer is tried again a few times, and stays in the file.
    func end(tries: Int = 5) {
        lock.lock()
        on = false
        waited = []
        close()
        let left = !held.isEmpty
        lock.unlock()
        guard left, tries > 0 else { return }
        DispatchQueue.global().asyncAfter(deadline: .now() + retryAfter) { [weak self] in
            guard let self = self, !self.active else { return }
            self.end(tries: tries - 1)
        }
    }

    /// At start-up: what a helper that crashed left open.
    func recover() {
        lock.lock()
        if let data = FileManager.default.contents(atPath: file) {
            held = (try? JSONDecoder().decode([Held].self, from: data)) ?? []
            if held.isEmpty { save() }
        }
        lock.unlock()
        if !held.isEmpty { end() }
    }

    private func close() {
        guard !held.isEmpty else { return }
        if !control.screenReader {
            held = held.filter { one in
                guard control.started(one.pid) == one.started else { return false }
                control.turn(false, one.pid)
                return control.isOn(one.pid) != false
            }
        } else {
            held = []
        }
        save()
    }

    private func save() {
        guard !held.isEmpty, let data = try? JSONEncoder().encode(held) else {
            unlink(file)
            return
        }
        FileManager.default.createFile(atPath: file, contents: data, attributes: [.posixPermissions: 0o600])
    }
}
