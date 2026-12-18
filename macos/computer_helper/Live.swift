import AppKit
import ApplicationServices
import Carbon.HIToolbox
import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers
import Vision

// Live mode (experimental): the helper keeps the latest picture of the display under the pointer in memory and acts
// with the mouse and keyboard, the way the person would. Everything a caller can make happen goes through Broker's
// checks first; this file only holds the pure rules (unit-tested) and the machine side (AppKit, ScreenCaptureKit,
// Accessibility, Quartz events). Nothing here writes a frame to disk.

// MARK: - Pure rules

/// One picture of one display. `display` is in global Core Graphics points (origin at the top left of the primary
/// display); `thumb` is a 32x18 grey thumbnail used to tell whether the screen changed.
struct LiveFrame {
    let seq: Int
    let at: TimeInterval
    let image: CGImage
    let display: CGRect
    let thumb: [UInt8]
    /// When the capture of this picture began (wall clock; 0 when not known). A capture that began before an action ended
    /// shows the screen from before it.
    var captureStart: TimeInterval = 0
}

/// Where the front app's front window is: on screen at a rect, no window at all, or not known (fail closed).
enum FrontWindow: Equatable {
    case on(CGRect)
    case noWindow
    case unknown
}

/// One on-screen window as the window server lists it (front to back), for picking what the AI sees.
struct LiveWindow: Equatable {
    let pid: Int32
    let layer: Int
    let alpha: Double
    let bounds: CGRect
}

struct HitInfo: Equatable {
    let role: String
    let title: String
    let pid: Int32
    let bundleID: String?
    /// AX subrole: a window's close button is role AXButton with subrole AXCloseButton.
    var subrole: String = ""
    /// The helper's own window (the effects' screen-edge frame) or macOS's see-through layer over a whole screen was on
    /// top, and the app underneath could not say what is at the point: the step asks, like a committing one (fail closed).
    var unread: Bool = false
}

/// One on-screen window as the window list gives it, front to back: pure data for the rules below.
struct ListedWindow: Equatable {
    let pid: Int32
    let path: String          // the owner's executable, from the kernel (proc_pidpath), not its name
    let bounds: CGRect
    let alpha: Double
}

/// An element the helper read from the front window, in global points. `ref` is the accessibility element (opaque here
/// so the rules and the fakes need no AXUIElement).
struct LiveElement {
    let role: String
    let title: String
    let value: String
    let frame: CGRect
    let pid: Int32
    let ref: AnyObject?
    var subrole: String = ""
}

enum MouseButton: String { case left, right }

/// One thing the helper does on the machine.
enum LiveOp {
    case click(CGPoint, MouseButton, Int)
    case drag(CGPoint, CGPoint)
    case scroll(CGPoint, Int, Int)            // point, dy lines (+ is down), dx lines
    case type(String)
    case key(CGEventFlags, CGKeyCode)
    case press(AnyObject, CGRect)              // the element, and where the last look saw it (only for the glow)
    case setText(AnyObject, String, CGRect)
    case open(String)

    /// A short, plain description for the approval panel and the log. Never holds the typed text: the panel shows that
    /// in full on its own line.
    var kindName: String {
        switch self {
        case .click: return "click"
        case .drag: return "drag"
        case .scroll: return "scroll"
        case .type: return "type"
        case .key: return "key"
        case .press: return "press"
        case .setText: return "set_text"
        case .open: return "open"
        }
    }

    /// Which fixed phrase the banner says for this step (StepNote). Says nothing of what the step carries.
    var noteKind: StepNote.Kind {
        switch self {
        case .click: return .click
        case .drag: return .drag
        case .scroll: return .scroll
        case .type, .setText: return .type
        case .key: return .key
        case .press: return .press
        case .open: return .open
        }
    }
}

enum LiveRules {
    /// The step panel that first carries the "don't ask each step" hint, counted per session.
    static let freeHintFrom = 3

    /// The hint shows on the 3rd step panel of a session and every one after it, never in a free run, and only where the
    /// checkbox it names exists (the session request panel offers it to a verified AI only).
    static func showsFreeHint(panelNumber: Int, freeRun: Bool, verified: Bool) -> Bool {
        !freeRun && verified && panelNumber >= freeHintFrom
    }

    /// Apps no live action may touch at all: the places where permissions, passwords and ShellBot's own decisions live.
    /// Prefix match on the bundle id (lowercased).
    static let blockedPrefixes: [String] = [
        "com.apple.systempreferences", "com.apple.settings", "com.apple.keychainaccess", "com.apple.passwords",
        "com.apple.securityagent", "com.apple.localauthentication", "com.apple.loginwindow", "com.apple.coreautha",
        "com.apple.screensharing", "com.1password", "com.agilebits", "com.bitwarden", "com.lastpass", "com.dashlane",
        "com.h2ocloud.shellframe",
        // Remote desktop and remote control: a step there acts on another machine.
        "com.microsoft.rdc", "com.microsoft.windowsapp", "com.teamviewer", "com.anydesk", "com.realvnc", "tv.parsec",
        "com.splashtop", "com.carriez.rustdesk", "com.p5sys.jump", "com.apple.remotedesktop", "com.google.chromeremotedesktop",
        // VPN and network clients: a step there changes how this Mac reaches networks.
        "com.cisco.anyconnect", "com.cisco.secureclient", "com.paloaltonetworks.globalprotect", "com.fortinet", "net.openvpn",
        "com.wireguard", "io.tailscale", "com.tailscale", "com.nordvpn", "com.expressvpn", "com.privateinternetaccess",
        "com.zscaler", "com.cloudflare.1dot1dot1dot1", "com.f5.", "com.checkpoint.", "net.pulsesecure", "com.pulsesecure",
        "com.ivanti",
    ]

    /// Blocked, and also when the app cannot be told: a step whose target app is unknown is refused (fail closed).
    /// The front window of `pid`: the first normal (layer 0), visible, not tiny window in front-to-back order.
    static func frontWindow(of pid: Int32, in windows: [LiveWindow]) -> CGRect? {
        windows.first { $0.pid == pid && $0.layer == 0 && $0.alpha > 0.01 && $0.bounds.width >= 40 && $0.bounds.height >= 40 }?.bounds
    }

    /// No front app, or an empty window list, is "unknown": nothing may act on it.
    static func frontWindowState(of pid: Int32?, in windows: [LiveWindow]) -> FrontWindow {
        guard let pid = pid, !windows.isEmpty else { return .unknown }
        return frontWindow(of: pid, in: windows).map { .on($0) } ?? .noWindow
    }

    /// Key events carry text as is only with a plain keyboard layout. An input method (Zhuyin, Pinyin, Kana ...)
    /// reads the key code instead and turns it into its own letters, so text is then put into the field directly.
    static func keysTypeAsIs(inputSourceType: String?) -> Bool {
        inputSourceType == (kTISTypeKeyboardLayout as String)
    }

    /// The display that holds most of `rect`; nil when it is on none.
    static func displayIndex(for rect: CGRect, displays: [CGRect]) -> Int? {
        var best: (Int, CGFloat)? = nil
        for (i, d) in displays.enumerated() {
            let r = d.intersection(rect)
            guard !r.isNull, r.width > 0, r.height > 0 else { continue }
            let area = r.width * r.height
            if best == nil || area > best!.1 { best = (i, area) }
        }
        return best?.0
    }

    /// A key that closes or deletes (cmd+w, cmd+q, cmd+delete and the like): the step panel says so in red.
    static func closesOrDeletes(_ keys: String?) -> Bool {
        guard let keys = keys, !keys.isEmpty else { return false }
        let (cmd, key) = CommitRules.parseKeys(keys)
        return cmd && (["w", "q"].contains(key) || CommitRules.deleteNames.contains(key))
    }

    static func isBlocked(bundleID: String?) -> Bool {
        guard let id = bundleID?.lowercased(), !id.isEmpty else { return true }
        return blockedPrefixes.contains { id == $0 || id.hasPrefix($0 + ".") || id.hasPrefix($0) }
    }

    /// Known apps by kind. Anything else is general. A wrong "general" costs a missing extra question, so the lists
    /// lean wide.
    static let communication = ["com.apple.mail", "com.apple.mobilesms", "com.apple.facetime", "com.tinyspeck.slackmacgap",
                                "jp.naver.line.mac", "ru.keepcoder.telegram", "org.telegram", "net.whatsapp.whatsapp",
                                "desktop.whatsapp", "com.microsoft.teams", "com.microsoft.teams2", "com.hnc.discord",
                                "com.microsoft.outlook", "us.zoom.xos", "com.google.chat", "com.readdle.smartemail"]
    static let browsers = ["com.apple.safari", "com.google.chrome", "org.mozilla.firefox", "com.microsoft.edgemac",
                           "company.thebrowser.browser", "com.brave.browser", "com.operasoftware.opera", "com.vivaldi.vivaldi",
                           "com.openai.atlas", "ai.perplexity.comet"]
    static let fileManagers = ["com.apple.finder", "com.binarynights.forklift", "com.cocoatech.pathfinder"]
    static let finance = ["com.apple.wallet", "com.apple.stocks", "com.paypal", "com.intuit"]
    /// Apps that run commands or other agents: terminals and SSH clients, script and automation tools, launchers,
    /// code editors with a built-in terminal, other AI apps. A step there is a command the tab's own permission mode
    /// never saw, so every step asks the person.
    static let powerTools = ["com.apple.terminal", "com.googlecode.iterm2", "dev.warp", "net.kovidgoyal.kitty", "io.alacritty",
                             "org.alacritty", "com.github.wez.wezterm", "co.zeit.hyper", "com.mitchellh.ghostty", "com.termius",
                             "com.panic.prompt", "com.apple.scripteditor2", "com.apple.automator", "com.apple.shortcuts",
                             "com.latenightsw.scriptdebugger", "com.stairways.keyboardmaestro", "com.apple.spotlight",
                             "com.raycast.macos", "com.runningwithcrayons.alfred", "com.apple.activitymonitor",
                             "com.microsoft.vscode", "com.todesktop.230313mzl4w4u92", "com.exafunction.windsurf", "dev.zed.zed",
                             "com.jetbrains.", "com.apple.dt.xcode", "com.openai.chat", "com.openai.codex", "com.anthropic.",
                             "ai.perplexity.mac"]

    static func category(bundleID: String?) -> Category {
        guard let id = bundleID?.lowercased() else { return .general }
        func has(_ list: [String]) -> Bool { list.contains { id == $0 || id.hasPrefix($0 + ".") || id.hasPrefix($0) } }
        if has(communication) { return .communication }
        if has(browsers) { return .browser }
        if has(fileManagers) { return .fileManager }
        if has(finance) { return .finance }
        if has(powerTools) { return .powerTool }
        return .general
    }

    /// The tier of a live action: the existing Tiering, and an unverified AI (pi, opencode: nothing to check its
    /// signature against) asks the person for every action.
    static func tier(action: Action, category: Category, role: String?, title: String?, keys: String?, commit: Bool,
                     verified: Bool, free: Bool = false) -> Tier {
        let t = Tiering.tier(for: action, appCategory: category, elementRole: role, elementTitle: title, keys: keys,
                             commitFlag: commit, mode: .foreground)
        if action != .read && !verified { return .L3 }
        if action != .read && menuItemClosesOrDeletes(role: role, title: title) { return .L3 }
        // "Don't ask each step": a step that asked only because of the app's kind (browser, file manager, chat,
        // terminal) runs. Finance apps never get here (refused before the tier).
        if free && action != .read && t == .L3
            && !stillAsksWhenFree(category: category, title: title, keys: keys, commit: commit) {
            return action == .coordinate ? .L2F : .L2
        }
        return t
    }

    /// The program that owns the frontmost window under `p`: the helper's own windows, fully transparent ones and macOS's
    /// own see-through layers over a whole screen (Notification Center, the Dock: PanelOcclusion) skipped.
    static func owner(at p: CGPoint, windows: [ListedWindow], ownPid: Int32, screens: [CGRect]) -> Int32? {
        windows.first { w in
            w.pid != ownPid && w.alpha > 0 && w.bounds.contains(p)
                && !PanelOcclusion.isSystemScreenLayer(ownerPath: w.path, bounds: w.bounds, screens: screens)
        }?.pid
    }

    /// The accessibility lookup at `p` answered with a program that has one of those see-through layers over the point
    /// (Notification Center, the Dock).
    static func hitIsScreenLayer(pid: Int32, at p: CGPoint, windows: [ListedWindow], screens: [CGRect]) -> Bool {
        windows.contains { w in
            w.pid == pid && w.bounds.contains(p)
                && PanelOcclusion.isSystemScreenLayer(ownerPath: w.path, bounds: w.bounds, screens: screens)
        }
    }

    /// Such an answer stands (nil) when that program also has a window of its own at the point (a banner, the Dock's bar).
    /// Else it cannot be told whether the click reaches it or the app underneath: that app (its kind still counts),
    /// marked unread, so the step asks (fail closed).
    static func layerAnswer(pid: Int32, at p: CGPoint, windows: [ListedWindow], ownPid: Int32, screens: [CGRect],
                            bundleID: (Int32) -> String?) -> HitInfo? {
        let under = owner(at: p, windows: windows, ownPid: ownPid, screens: screens)
        if under == pid { return nil }
        let who = under ?? pid
        return HitInfo(role: "", title: "", pid: who, bundleID: bundleID(who), unread: true)
    }

    /// What a lookup that hit the helper's own window stands for: the element the app underneath gave,
    /// else that app marked `unread`, and the step asks like a committing one (fail closed).
    static func underneath(appElement: HitInfo?, owner: Int32, bundleID: String?) -> HitInfo {
        if let e = appElement, e.pid == owner { return e }
        return HitInfo(role: "", title: "", pid: owner, bundleID: bundleID, unread: true)
    }

    /// The steps that still ask the person while "don't ask each step" is on: the irreversible ones. A title that
    /// sends, deletes or pays; a key that commits (cmd+Enter, cmd+delete, cmd+q, Enter in a chat); a key that closes
    /// (cmd+w, maybe unsaved); Enter in a terminal, script tool or AI app (a command; the AI's tab has its own shell);
    /// the AI's own commit flag (also set for a window's close button and a drop on the Trash).
    static func stillAsksWhenFree(category: Category, title: String?, keys: String?, commit: Bool) -> Bool {
        // Terminals, script tools, launchers, editors with a terminal and AI apps: every step still asks. Enter is not
        // the only way to run something there (ctrl+m, ctrl+j, a pasted line break, a Run button), and the AI's own tab
        // already has a shell.
        if category == .powerTool { return true }
        return commit || CommitRules.titleIsCommit(title) || CommitRules.keysAreCommit(keys, category: category)
            || closesOrDeletes(keys) || titleCloses(title)
    }

    /// A control whose title closes, quits, deletes, clears or empties (a browser tab's Close button, Remove, Clear ...):
    /// the menu words, for any role.
    static func titleCloses(_ title: String?) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return closingMenuWords.contains { t.contains($0) }
    }

    /// Roles that Enter or Space presses when focused: then the focused control's title decides, as a click on it would.
    static let pressable: Set<String> = ["AXButton", "AXMenuItem", "AXMenuButton", "AXLink", "AXPopUpButton", "AXRadioButton",
                                         "AXCheckBox", "AXDisclosureTriangle"]

    static func keyPresses(_ keys: String?) -> Bool {
        guard let k = keys, !k.isEmpty else { return false }
        return CommitRules.isEnter(k) || CommitRules.parseKeys(k).key == "space"
    }

    /// A window's close button. AX says so (subrole AXCloseButton); when AX only knows the window, or an untitled button
    /// with no subrole, a click in the top-left corner of the front window counts as one (the traffic lights sit there).
    static func clickCloses(hitRole: String?, hitSubrole: String?, hitTitle: String?, point: CGPoint?, frontWindow: CGRect?) -> Bool {
        if hitSubrole == "AXCloseButton" || hitRole == "AXCloseButton" { return true }
        if ["AXMinimizeButton", "AXZoomButton", "AXFullScreenButton"].contains(hitSubrole ?? "") { return false }
        // AX knows nothing precise here: the window itself, or an untitled button (the traffic lights have no title).
        let vague: Set<String> = ["", "AXWindow", "AXUnknown", "AXGroup", "AXToolbar", "AXTitlebar"]
        let untitledButton = hitRole == "AXButton" && (hitTitle ?? "").isEmpty
        guard vague.contains(hitRole ?? "") || untitledButton, let p = point, let w = frontWindow else { return false }
        return p.x >= w.minX && p.x <= w.minX + 80 && p.y >= w.minY && p.y <= w.minY + 40
    }

    /// A drop on the Trash (in the Dock or a Finder sidebar): the dragged things are deleted.
    static func dropDeletes(title: String?) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return t == "bin" || ["trash", "垃圾桶", "废纸篓", "ゴミ箱"].contains { t.contains($0) }
    }

    /// Menu items that close, quit, delete, trash, empty or erase. Lowercase substrings; a false positive costs one approval.
    static let closingMenuWords: [String] = [
        "quit", "close", "delete", "trash", "move to bin", "empty", "erase", "remove", "clear", "discard", "revert",
        "log out", "shut down", "restart", "force", "reset", "uninstall", "sign out", "replace", "format",
        "結束", "關閉", "刪除", "垃圾桶", "清空", "清除", "抹除", "移除", "丟棄", "回復成", "登出", "關機", "重新開機", "強制",
        "重置", "重設", "解除安裝", "取代", "格式化",
        "退出", "关闭", "删除", "废纸篓", "清除",
        "終了", "閉じる", "削除", "ゴミ箱", "空にする", "消去",
    ]

    /// A menu item (pressed, or clicked at its place) that closes or deletes: it waits for the person, with a red line.
    static func menuItemClosesOrDeletes(role: String?, title: String?) -> Bool {
        guard role == "AXMenuItem", let t = title?.lowercased(), !t.isEmpty else { return false }
        return closingMenuWords.contains { t.contains($0) }
    }

    static let frameMaxAge: TimeInterval = 15

    /// nil when `asked` names the newest frame this pane looked at and it is fresh; else the refusal code.
    static func seqProblem(asked: Int?, lastLooked: Int?, lastLookedAt: TimeInterval?, now: TimeInterval) -> String? {
        guard let last = lastLooked, let at = lastLookedAt else { return "no_frame" }
        guard let asked = asked, asked == last else { return "stale_frame" }
        return now - at > frameMaxAge ? "stale_frame" : nil
    }

    /// Frame pixels of a frame of `frameW` x `frameH` taken of `display` → global points. nil outside the frame.
    static func toScreen(x: Double, y: Double, frameW: Int, frameH: Int, display: CGRect) -> CGPoint? {
        guard frameW > 0, frameH > 0, x.isFinite, y.isFinite, x >= 0, y >= 0, x < Double(frameW), y < Double(frameH) else {
            return nil
        }
        return CGPoint(x: display.minX + CGFloat(x / Double(frameW)) * display.width,
                       y: display.minY + CGFloat(y / Double(frameH)) * display.height)
    }

    static func toFrame(_ r: CGRect, frameW: Int, frameH: Int, display: CGRect) -> CGRect {
        guard display.width > 0, display.height > 0 else { return .zero }
        let sx = CGFloat(frameW) / display.width, sy = CGFloat(frameH) / display.height
        return CGRect(x: ((r.minX - display.minX) * sx).rounded(), y: ((r.minY - display.minY) * sy).rounded(),
                      width: (r.width * sx).rounded(), height: (r.height * sy).rounded())
    }

    /// The person touched the mouse or keyboard within `quiet` seconds, and it was not the helper's own event.
    static let quiet: TimeInterval = 1.0
    static func personActive(secondsSinceInput: TimeInterval, secondsSinceOwnPost: TimeInterval) -> Bool {
        secondsSinceInput < quiet && secondsSinceOwnPost > secondsSinceInput + 0.25
    }

    /// A point inside one of the helper's own panels: an action there is refused before any event is posted.
    static func hitsPanel(_ p: CGPoint, panels: [CGRect]) -> Bool {
        panels.contains { $0.insetBy(dx: -8, dy: -8).contains(p) }
    }

    /// Thumbnails differ when more than 1.5% of their cells moved by more than 12 grey levels.
    static func changed(_ a: [UInt8]?, _ b: [UInt8]?) -> Bool {
        guard let a = a, let b = b, a.count == b.count, !a.isEmpty else { return true }
        var n = 0
        for i in 0..<a.count where abs(Int(a[i]) - Int(b[i])) > 12 { n += 1 }
        return Double(n) / Double(a.count) > 0.015
    }

    static let maxText = 2000

    private static let named: [String: Int] = [
        "return": kVK_Return, "enter": kVK_Return, "tab": kVK_Tab, "space": kVK_Space, "delete": kVK_Delete,
        "backspace": kVK_Delete, "esc": kVK_Escape, "escape": kVK_Escape, "forwarddelete": kVK_ForwardDelete,
        "left": kVK_LeftArrow, "right": kVK_RightArrow, "down": kVK_DownArrow, "up": kVK_UpArrow, "home": kVK_Home,
        "end": kVK_End, "pageup": kVK_PageUp, "pagedown": kVK_PageDown,
        "f1": kVK_F1, "f2": kVK_F2, "f3": kVK_F3, "f4": kVK_F4, "f5": kVK_F5, "f6": kVK_F6, "f7": kVK_F7, "f8": kVK_F8,
        "f9": kVK_F9, "f10": kVK_F10, "f11": kVK_F11, "f12": kVK_F12,
        "a": kVK_ANSI_A, "b": kVK_ANSI_B, "c": kVK_ANSI_C, "d": kVK_ANSI_D, "e": kVK_ANSI_E, "f": kVK_ANSI_F,
        "g": kVK_ANSI_G, "h": kVK_ANSI_H, "i": kVK_ANSI_I, "j": kVK_ANSI_J, "k": kVK_ANSI_K, "l": kVK_ANSI_L,
        "m": kVK_ANSI_M, "n": kVK_ANSI_N, "o": kVK_ANSI_O, "p": kVK_ANSI_P, "q": kVK_ANSI_Q, "r": kVK_ANSI_R,
        "s": kVK_ANSI_S, "t": kVK_ANSI_T, "u": kVK_ANSI_U, "v": kVK_ANSI_V, "w": kVK_ANSI_W, "x": kVK_ANSI_X,
        "y": kVK_ANSI_Y, "z": kVK_ANSI_Z,
        "0": kVK_ANSI_0, "1": kVK_ANSI_1, "2": kVK_ANSI_2, "3": kVK_ANSI_3, "4": kVK_ANSI_4, "5": kVK_ANSI_5,
        "6": kVK_ANSI_6, "7": kVK_ANSI_7, "8": kVK_ANSI_8, "9": kVK_ANSI_9,
        "-": kVK_ANSI_Minus, "=": kVK_ANSI_Equal, "[": kVK_ANSI_LeftBracket, "]": kVK_ANSI_RightBracket,
        ";": kVK_ANSI_Semicolon, "'": kVK_ANSI_Quote, ",": kVK_ANSI_Comma, ".": kVK_ANSI_Period, "/": kVK_ANSI_Slash,
        "\\": kVK_ANSI_Backslash, "`": kVK_ANSI_Grave,
    ]

    /// "cmd+shift+t" → (flags, key code). One key, any modifiers. nil when the key is unknown or missing.
    static func parseCombo(_ text: String) -> (CGEventFlags, CGKeyCode)? {
        var flags: CGEventFlags = []
        var key: Int?
        let lowered = text.lowercased().replacingOccurrences(of: "\u{2318}", with: "cmd+")
        let parts = lowered.split(separator: "+", omittingEmptySubsequences: false).map {
            $0.trimmingCharacters(in: .whitespaces)
        }
        for (i, p) in parts.enumerated() {
            if p.isEmpty {
                // "cmd++" ends with an empty part after a "+": that is the plus key, which needs shift+=.
                if i == parts.count - 1 && i > 0 { key = kVK_ANSI_Equal; flags.insert(.maskShift) }
                continue
            }
            switch p {
            case "cmd", "command", "meta", "super": flags.insert(.maskCommand)
            case "shift": flags.insert(.maskShift)
            case "alt", "option", "opt": flags.insert(.maskAlternate)
            case "ctrl", "control": flags.insert(.maskControl)
            case "fn": flags.insert(.maskSecondaryFn)
            default:
                guard key == nil, let code = named[p] else { return nil }
                key = code
            }
        }
        guard let k = key else { return nil }
        return (flags, CGKeyCode(k))
    }
}

// MARK: - The machine side

/// What Broker needs from the machine for live mode. The real one is below; the unit tests use a fake.
protocol LiveBackend: AnyObject {
    var accessibility: Bool { get }
    var screenRecording: Bool { get }
    var streaming: Bool { get }
    func startStream()
    func stopStream()
    func latest() -> LiveFrame?
    /// Blocks up to `timeout` for a frame whose thumbnail differs from `than`; nil when none came.
    func waitForChange(than: [UInt8]?, timeout: TimeInterval) -> LiveFrame?
    /// After an action that ended at `actionAt` (wall clock): the picture of the screen once it has settled (Settle), at most
    /// `Settle.maxWait` later. `before` is the thumbnail of the screen the action started from. nil when no picture could be had.
    func settledFrame(after actionAt: TimeInterval, before: [UInt8]?) -> LiveFrame?
    func jpeg(_ frame: LiveFrame, maxEdge: Int) -> (data: Data, width: Int, height: Int)?
    func frontApp() -> RunningApp?
    /// The front app's front window, in global points.
    func frontWindowState() -> FrontWindow
    /// Every active display's bounds, in global points.
    func displays() -> [CGRect]
    /// mac_type sends key events (a plain keyboard layout) rather than putting the text in directly (an input method).
    func typesWithKeys() -> Bool
    func elements(within display: CGRect, limit: Int) -> (title: String, items: [LiveElement])
    func ocr(_ frame: LiveFrame) -> [(text: String, rect: CGRect)]
    func hitTest(_ p: CGPoint) -> HitInfo?
    /// The front app's focused element (nil when there is none, or it belongs to another app).
    func focused() -> HitInfo?
    func bundleID(pid: Int32) -> String?
    func perform(_ op: LiveOp) -> String?
    func secondsSinceInput() -> TimeInterval
    func secondsSinceOwnPost() -> TimeInterval
    func ownPanelFrames() -> [CGRect]
    func crop(_ frame: LiveFrame, around: CGRect?) -> Data?
    func setBanner(_ on: Bool)
    /// The banner says `text` persistently (the AI is waiting for the person), or its normal text again for nil.
    func setWaiting(_ text: String?)
    /// The two visual effects' switches, as the last request carried them (Fx.swift). Purely visual.
    func setFx(cursor: Bool, screen: Bool)
    func requestPermissions()
}

final class RealLiveBackend: LiveBackend {
    static let interval: TimeInterval = 0.5

    private let lock = NSCondition()
    private var frame: LiveFrame?
    private var seq = 0
    private var timer: DispatchSourceTimer?
    private var capturing = false
    private var content: (SCShareableContent, TimeInterval)?
    private var lastOwnPost: TimeInterval = 0
    /// The red banner on every screen: says an AI is acting, what each step is for a moment, and has the Stop button.
    private let banner = LiveBanner()
    /// The cursor glow and the screen frame: the person sees whose pointer it is (Fx.swift).
    private let fx = FxOverlay()
    private let queue = DispatchQueue(label: "shellbot.computer.live")

    var accessibility: Bool { AXIsProcessTrusted() }
    var screenRecording: Bool { CGPreflightScreenCaptureAccess() }

    var streaming: Bool {
        lock.lock(); defer { lock.unlock() }
        return timer != nil
    }

    func startStream() {
        lock.lock(); defer { lock.unlock() }
        guard timer == nil else { return }
        let t = DispatchSource.makeTimerSource(queue: queue)
        t.schedule(deadline: .now(), repeating: RealLiveBackend.interval)
        t.setEventHandler { [weak self] in self?.captureOnce() }
        timer = t
        t.resume()
    }

    func stopStream() {
        lock.lock()
        timer?.cancel()
        timer = nil
        frame = nil
        content = nil
        lock.unlock()
    }

    func latest() -> LiveFrame? {
        lock.lock(); defer { lock.unlock() }
        return frame
    }

    func waitForChange(than: [UInt8]?, timeout: TimeInterval) -> LiveFrame? {
        let deadline = Date().addingTimeInterval(timeout)
        lock.lock(); defer { lock.unlock() }
        while true {
            if let f = frame, LiveRules.changed(than, f.thumb) { return f }
            if !lock.wait(until: deadline) { return nil }
        }
    }

    func settledFrame(after actionAt: TimeInterval, before: [UInt8]?) -> LiveFrame? {
        var samples: [Settle.Sample] = []
        var frames: [LiveFrame] = []
        var lastSeq = -1
        var prev = before
        while true {
            if let f = latest(), f.seq != lastSeq {
                lastSeq = f.seq
                if f.captureStart >= actionAt {
                    samples.append(Settle.Sample(at: f.at, moved: Settle.moved(prev, f.thumb)))
                    frames.append(f)
                    prev = f.thumb
                }
            }
            switch Settle.verdict(actionAt: actionAt, now: Date().timeIntervalSince1970, samples: samples) {
            case .use(let i): return frames[i]
            case .giveUp: return nil
            case .wait: break
            }
            guard streaming else { return nil }     // the session ended meanwhile
            // The timer's 0.5 s is too slow to see a screen settle: ask for pictures ourselves while we wait.
            queue.async { [weak self] in self?.captureOnce() }
            lock.lock()
            _ = lock.wait(until: Date().addingTimeInterval(0.08))
            lock.unlock()
        }
    }

    private static func activeDisplays() -> [CGDirectDisplayID] {
        var ids = [CGDirectDisplayID](repeating: 0, count: 16)
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(16, &ids, &count) == .success else { return [] }
        return Array(ids.prefix(Int(count)))
    }

    func displays() -> [CGRect] { RealLiveBackend.activeDisplays().map { CGDisplayBounds($0) } }

    func frontWindowState() -> FrontWindow {
        guard let front = NSWorkspace.shared.frontmostApplication, front.processIdentifier != getpid() else { return .unknown }
        let raw = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        let windows: [LiveWindow] = raw.compactMap { w in
            guard let pid = w[kCGWindowOwnerPID as String] as? Int,
                  let dict = w[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: dict) else { return nil }
            return LiveWindow(pid: Int32(pid), layer: (w[kCGWindowLayer as String] as? Int) ?? 0,
                              alpha: (w[kCGWindowAlpha as String] as? Double) ?? 1, bounds: bounds)
        }
        return LiveRules.frontWindowState(of: front.processIdentifier, in: windows)
    }

    func typesWithKeys() -> Bool { LiveRules.keysTypeAsIs(inputSourceType: RealLiveBackend.inputSourceType()) }

    static func inputSourceType() -> String? {
        guard let src = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
              let raw = TISGetInputSourceProperty(src, kTISPropertyInputSourceType) else { return nil }
        return Unmanaged<CFString>.fromOpaque(raw).takeUnretainedValue() as String
    }

    /// Puts text at the caret of the front app's focused field (its selected text), without key events.
    static func insertIntoFocused(_ text: String) -> String? {
        var ref: CFTypeRef?
        guard AXUIElementCopyAttributeValue(AXUIElementCreateSystemWide(), kAXFocusedUIElementAttribute as CFString, &ref) == .success,
              let r = ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return "input_method" }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        var pid: pid_t = 0
        guard AXUIElementGetPid(el, &pid) == .success, pid == NSWorkspace.shared.frontmostApplication?.processIdentifier else {
            return "input_method"
        }
        var settable = DarwinBoolean(false)
        guard AXUIElementIsAttributeSettable(el, kAXSelectedTextAttribute as CFString, &settable) == .success, settable.boolValue,
              AXUIElementSetAttributeValue(el, kAXSelectedTextAttribute as CFString, text as CFString) == .success else {
            return "input_method"
        }
        return nil
    }

    /// The display the AI sees: the one holding the front app's front window, so it sees what it acts on;
    /// the one under the pointer when the front app has no window on screen.
    private func displayForCapture() -> CGDirectDisplayID {
        let ids = RealLiveBackend.activeDisplays()
        if case .on(let w) = frontWindowState(), let i = LiveRules.displayIndex(for: w, displays: ids.map { CGDisplayBounds($0) }) {
            return ids[i]
        }
        return RealLiveBackend.displayUnderPointer()
    }

    private static func displayUnderPointer() -> CGDirectDisplayID {
        let p = CGEvent(source: nil)?.location ?? .zero
        var id = CGDirectDisplayID(0)
        var count: UInt32 = 0
        if CGGetDisplaysWithPoint(p, 1, &id, &count) == .success, count > 0 { return id }
        return CGMainDisplayID()
    }

    private func captureOnce() {
        lock.lock()
        if capturing || timer == nil { lock.unlock(); return }
        capturing = true
        let cached = content
        lock.unlock()
        let now = Date().timeIntervalSince1970
        let use: (SCShareableContent) -> Void = { [weak self] c in self?.capture(with: c) }
        // The cached list is up to 5 s old: a listening bar that came up since is not in it yet, so a bar that is running
        // but not listed makes the list be read again (at most once a second: a bar without a window is never listed).
        if let (c, at) = cached, now - at < 5, !needsFreshContent(c, now: now) {
            use(c)
            return
        }
        SCShareableContent.getExcludingDesktopWindows(false, onScreenWindowsOnly: true) { [weak self] c, _ in
            guard let self = self else { return }
            guard let c = c else { self.done(nil, display: .zero, started: now); return }
            self.lock.lock(); self.content = (c, Date().timeIntervalSince1970); self.lock.unlock()
            use(c)
        }
    }

    private var lastSpeechScan: TimeInterval = 0

    private func needsFreshContent(_ c: SCShareableContent, now: TimeInterval) -> Bool {
        guard now - lastSpeechScan >= 1 else { return false }
        lastSpeechScan = now
        let listed = Set(c.applications.map { $0.processID })
        return SpeechBar.running().contains { !listed.contains($0) }
    }

    private func capture(with c: SCShareableContent) {
        let started = Date().timeIntervalSince1970
        let did = displayForCapture()
        guard let d = c.displays.first(where: { $0.displayID == did }) ?? c.displays.first else {
            done(nil, display: .zero, started: started); return
        }
        // The helper's own windows (the banner, the panels) and the voice-mode listening bar (sf-speech, found by its path)
        // are left out of what the AI sees, and of what counts as a change on the screen.
        let leftOut = c.applications.filter { $0.processID == getpid() || SpeechBar.isBar(pid: $0.processID) }
        let filter = SCContentFilter(display: d, excludingApplications: leftOut, exceptingWindows: [])
        let cfg = SCStreamConfiguration()
        let bounds = CGDisplayBounds(d.displayID)
        // Points, not pixels: the AI never gets more than 1600 px on a side anyway.
        cfg.width = max(1, Int(bounds.width))
        cfg.height = max(1, Int(bounds.height))
        cfg.showsCursor = true
        SCScreenshotManager.captureImage(contentFilter: filter, configuration: cfg) { [weak self] img, _ in
            self?.done(img, display: bounds, started: started)
        }
    }

    private func done(_ img: CGImage?, display: CGRect, started: TimeInterval) {
        lock.lock()
        capturing = false
        if let img = img, timer != nil {
            seq += 1
            frame = LiveFrame(seq: seq, at: Date().timeIntervalSince1970, image: img, display: display,
                              thumb: RealLiveBackend.thumbnail(img), captureStart: started)
            lock.broadcast()
        }
        lock.unlock()
    }

    static func thumbnail(_ img: CGImage) -> [UInt8] {
        let w = 32, h = 18
        var px = [UInt8](repeating: 0, count: w * h)
        let ok = px.withUnsafeMutableBytes { buf -> Bool in
            guard let ctx = CGContext(data: buf.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                                      space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
            else { return false }
            ctx.interpolationQuality = .low
            ctx.draw(img, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        return ok ? px : []
    }

    static func scaled(_ img: CGImage, maxEdge: Int) -> CGImage? {
        let w = img.width, h = img.height
        let s = min(1.0, Double(maxEdge) / Double(max(w, h)))
        let tw = max(1, Int(Double(w) * s)), th = max(1, Int(Double(h) * s))
        if tw == w && th == h { return img }
        guard let ctx = CGContext(data: nil, width: tw, height: th, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return nil }
        ctx.interpolationQuality = .medium
        ctx.draw(img, in: CGRect(x: 0, y: 0, width: tw, height: th))
        return ctx.makeImage()
    }

    static func encode(_ img: CGImage, type: UTType, quality: Double) -> Data? {
        let data = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(data, type.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, img, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        return CGImageDestinationFinalize(dest) ? data as Data : nil
    }

    /// The reply carries the picture as base64 next to the element and OCR lines, and the client reads at most 1 MiB:
    /// a picture over this many bytes is encoded again at a lower quality (a busy photo page at 1600 can get there).
    static let maxJPEG = 560_000

    func jpeg(_ frame: LiveFrame, maxEdge: Int) -> (data: Data, width: Int, height: Int)? {
        guard let s = RealLiveBackend.scaled(frame.image, maxEdge: maxEdge) else { return nil }
        var last: Data?
        for q in [0.6, 0.45, 0.3, 0.2] {
            guard let d = RealLiveBackend.encode(s, type: .jpeg, quality: q) else { return nil }
            last = d
            if d.count <= RealLiveBackend.maxJPEG { return (d, s.width, s.height) }
        }
        // Still too big at the lowest quality: a smaller picture rather than a reply the client cannot read.
        if maxEdge > 800, let small = RealLiveBackend.scaled(frame.image, maxEdge: 800),
           let d = RealLiveBackend.encode(small, type: .jpeg, quality: 0.3) {
            return (d, small.width, small.height)
        }
        return last.map { ($0, s.width, s.height) }
    }

    func crop(_ frame: LiveFrame, around: CGRect?) -> Data? {
        let img = frame.image
        var rect = CGRect(x: 0, y: 0, width: img.width, height: img.height)
        if let a = around {
            // Global points → image pixels, then a window of about 900 x 520 points around the target.
            let sx = CGFloat(img.width) / frame.display.width, sy = CGFloat(img.height) / frame.display.height
            let cx = (a.midX - frame.display.minX) * sx, cy = (a.midY - frame.display.minY) * sy
            let w = min(CGFloat(img.width), 900 * sx), h = min(CGFloat(img.height), 520 * sy)
            rect = CGRect(x: min(max(0, cx - w / 2), CGFloat(img.width) - w), y: min(max(0, cy - h / 2), CGFloat(img.height) - h),
                          width: w, height: h)
            // A red frame around the target, drawn on a copy.
            guard let part = img.cropping(to: rect),
                  let ctx = CGContext(data: nil, width: part.width, height: part.height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            else { return nil }
            ctx.draw(part, in: CGRect(x: 0, y: 0, width: part.width, height: part.height))
            let tx = (a.minX - frame.display.minX) * sx - rect.minX
            let ty = (a.minY - frame.display.minY) * sy - rect.minY
            let target = CGRect(x: tx, y: CGFloat(part.height) - ty - a.height * sy, width: max(a.width * sx, 24), height: max(a.height * sy, 24))
            ctx.setStrokeColor(NSColor.systemRed.cgColor)
            ctx.setLineWidth(4)
            ctx.stroke(target.insetBy(dx: -4, dy: -4))
            guard let marked = ctx.makeImage(), let small = RealLiveBackend.scaled(marked, maxEdge: 1000) else { return nil }
            return RealLiveBackend.encode(small, type: .png, quality: 1)
        }
        guard let small = RealLiveBackend.scaled(img, maxEdge: 1000) else { return nil }
        return RealLiveBackend.encode(small, type: .png, quality: 1)
    }

    func frontApp() -> RunningApp? {
        guard let a = NSWorkspace.shared.frontmostApplication else { return nil }
        return RunningApp(name: a.localizedName ?? (a.bundleIdentifier ?? "?"), bundleID: a.bundleIdentifier ?? "",
                          pid: a.processIdentifier, active: true)
    }

    func bundleID(pid: Int32) -> String? { NSRunningApplication(processIdentifier: pid)?.bundleIdentifier }

    static func attr(_ el: AXUIElement, _ name: String) -> AnyObject? {
        var v: AnyObject?
        return AXUIElementCopyAttributeValue(el, name as CFString, &v) == .success ? v : nil
    }

    private static func string(_ el: AXUIElement, _ name: String) -> String {
        if let s = attr(el, name) as? String { return s }
        if let n = attr(el, name) as? NSNumber { return n.stringValue }
        return ""
    }

    static func frame(_ el: AXUIElement) -> CGRect? {
        guard let p = attr(el, kAXPositionAttribute), let s = attr(el, kAXSizeAttribute),
              CFGetTypeID(p) == AXValueGetTypeID(), CFGetTypeID(s) == AXValueGetTypeID() else { return nil }
        var pt = CGPoint.zero, sz = CGSize.zero
        // swiftlint:disable:next force_cast
        AXValueGetValue(p as! AXValue, .cgPoint, &pt)
        // swiftlint:disable:next force_cast
        AXValueGetValue(s as! AXValue, .cgSize, &sz)
        return CGRect(origin: pt, size: sz)
    }

    static let actionable: Set<String> = [
        "AXButton", "AXTextField", "AXTextArea", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton",
        "AXComboBox", "AXSearchField", "AXLink", "AXMenuItem", "AXMenuBarItem", "AXTab", "AXSlider", "AXIncrementor",
        "AXDisclosureTriangle", "AXCell", "AXRow", "AXSegmentedControl", "AXSwitch", "AXToolbarButton", "AXImage",
    ]

    func elements(within display: CGRect, limit: Int) -> (title: String, items: [LiveElement]) {
        guard AXIsProcessTrusted(), let app = NSWorkspace.shared.frontmostApplication else { return ("", []) }
        let pid = app.processIdentifier
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.4)
        var out: [LiveElement] = []
        @discardableResult
        func consider(_ el: AXUIElement) -> String {
            let role = RealLiveBackend.string(el, kAXRoleAttribute)
            if RealLiveBackend.actionable.contains(role), let f = RealLiveBackend.frame(el), f.width >= 2, f.height >= 2,
               display.intersects(f) {
                var label = RealLiveBackend.string(el, kAXTitleAttribute)
                if label.isEmpty { label = RealLiveBackend.string(el, kAXDescriptionAttribute) }
                if label.isEmpty { label = RealLiveBackend.string(el, "AXPlaceholderValue") }
                var value = ""
                if role == "AXTextField" || role == "AXTextArea" || role == "AXComboBox" || role == "AXSearchField"
                    || role == "AXCheckBox" || role == "AXSlider" {
                    value = RealLiveBackend.string(el, kAXValueAttribute)
                }
                // a menu separator has no title and nothing to press
                if !(role == "AXMenuItem" && label.isEmpty) {
                    out.append(LiveElement(role: role, title: String(label.prefix(80)), value: String(value.prefix(80)),
                                           frame: f, pid: pid, ref: el, subrole: RealLiveBackend.string(el, kAXSubroleAttribute)))
                }
            }
            return role
        }
        // The app's menu bar first, so it is there when the app has no window (keys are refused then) and is never cut
        // off; the items of an open menu follow its title.
        if let bar = RealLiveBackend.attr(root, kAXMenuBarAttribute), CFGetTypeID(bar) == AXUIElementGetTypeID() {
            let barEl = bar as! AXUIElement  // swiftlint:disable:this force_cast
            for item in ((RealLiveBackend.attr(barEl, kAXChildrenAttribute) as? [AXUIElement]) ?? []).prefix(30) {
                consider(item)
                guard (RealLiveBackend.attr(item, kAXSelectedAttribute) as? Bool) == true else { continue }
                for menu in ((RealLiveBackend.attr(item, kAXChildrenAttribute) as? [AXUIElement]) ?? []).prefix(2) {
                    for entry in ((RealLiveBackend.attr(menu, kAXChildrenAttribute) as? [AXUIElement]) ?? []).prefix(80) {
                        consider(entry)
                    }
                }
            }
        }
        let win = (RealLiveBackend.attr(root, kAXFocusedWindowAttribute) ?? RealLiveBackend.attr(root, kAXMainWindowAttribute))
        guard let w = win, CFGetTypeID(w) == AXUIElementGetTypeID() else { return ("", out) }
        let window = w as! AXUIElement  // swiftlint:disable:this force_cast
        let title = RealLiveBackend.string(window, kAXTitleAttribute)
        var queue: [(AXUIElement, Int)] = [(window, 0)]
        var visited = 0
        let started = Date()
        while !queue.isEmpty && visited < 1500 && out.count < limit && Date().timeIntervalSince(started) < 1.5 {
            let (el, depth) = queue.removeFirst()
            visited += 1
            consider(el)
            if depth < 30, let kids = RealLiveBackend.attr(el, kAXChildrenAttribute) as? [AXUIElement] {
                for k in kids.prefix(200) { queue.append((k, depth + 1)) }
            }
        }
        return (String(title.prefix(120)), out)
    }

    func ocr(_ frame: LiveFrame) -> [(text: String, rect: CGRect)] {
        guard let img = RealLiveBackend.scaled(frame.image, maxEdge: 1600) else { return [] }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        request.recognitionLanguages = ["zh-Hant", "en-US", "ja-JP"]
        let handler = VNImageRequestHandler(cgImage: img, options: [:])
        guard (try? handler.perform([request])) != nil, let results = request.results else { return [] }
        var out: [(String, CGRect)] = []
        for r in results.prefix(300) {
            guard let top = r.topCandidates(1).first else { continue }
            let b = r.boundingBox  // normalised, origin at the bottom left
            let rect = CGRect(x: frame.display.minX + b.minX * frame.display.width,
                              y: frame.display.minY + (1 - b.maxY) * frame.display.height,
                              width: b.width * frame.display.width, height: b.height * frame.display.height)
            out.append((String(top.string.prefix(200)), rect))
        }
        return out
    }

    func hitTest(_ p: CGPoint) -> HitInfo? {
        guard AXIsProcessTrusted() else { return nil }
        fx.hideCursorNow()      // a glow still fading from the last step must not be what the lookup finds
        let sys = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(sys, 0.4)
        var el: AXUIElement?
        let found = AXUIElementCopyElementAtPosition(sys, Float(p.x), Float(p.y), &el) == .success
        var pid: pid_t = 0
        if found, let e = el { AXUIElementGetPid(e, &pid) }
        let windows = RealLiveBackend.listedWindows(), screens = RealLiveBackend.screenFrames()
        if found, let e = el, pid != getpid() {
            // Notification Center or the Dock answered where its see-through layer covers the whole screen: the answer
            // stands only when it has a window of its own there (a banner, the Dock's bar); else the step asks.
            if LiveRules.hitIsScreenLayer(pid: pid, at: p, windows: windows, screens: screens),
               let unsure = LiveRules.layerAnswer(pid: pid, at: p, windows: windows, ownPid: getpid(), screens: screens,
                                                  bundleID: { self.bundleID(pid: $0) }) {
                return unsure
            }
            return info(e, pid: pid)
        }
        guard let owner = LiveRules.owner(at: p, windows: windows, ownPid: getpid(), screens: screens) else { return nil }
        // Nothing answered at all: the app's name only, as before (the tier comes from its kind).
        guard found else { return HitInfo(role: "", title: "", pid: owner, bundleID: bundleID(pid: owner)) }
        // The helper's own window (the effects' screen-edge frame) answered: ask the app underneath (macOS's
        // see-through screen layers skipped) alone what is at the point, so a 「Send」 under the frame keeps its title.
        // When it cannot say, the step asks (LiveRules.underneath).
        let app = AXUIElementCreateApplication(owner)
        AXUIElementSetMessagingTimeout(app, 0.4)
        var inner: AXUIElement?
        var innerPid: pid_t = 0
        var appHit: HitInfo? = nil
        if AXUIElementCopyElementAtPosition(app, Float(p.x), Float(p.y), &inner) == .success, let ie = inner,
           AXUIElementGetPid(ie, &innerPid) == .success {
            appHit = info(ie, pid: innerPid)
        }
        return LiveRules.underneath(appElement: appHit, owner: owner, bundleID: bundleID(pid: owner))
    }

    private func info(_ e: AXUIElement, pid: pid_t) -> HitInfo {
        var label = RealLiveBackend.string(e, kAXTitleAttribute)
        if label.isEmpty { label = RealLiveBackend.string(e, kAXDescriptionAttribute) }
        return HitInfo(role: RealLiveBackend.string(e, kAXRoleAttribute), title: String(label.prefix(120)), pid: pid,
                       bundleID: bundleID(pid: pid), subrole: RealLiveBackend.string(e, kAXSubroleAttribute))
    }

    /// A ListedWindow for each on-screen window, front to back. The window list gives owners and bounds without any permission.
    static func listedWindows() -> [ListedWindow] {
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return list.compactMap { w in
            guard let pid = (w[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value,
                  let dict = w[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: dict) else { return nil }
            var buf = [CChar](repeating: 0, count: 4096)
            let path = proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 ? String(cString: buf) : ""
            return ListedWindow(pid: pid, path: path, bounds: bounds,
                                alpha: (w[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 1)
        }
    }

    /// Every display's frame in global (top-left) coordinates, the window list's: safe off the main thread.
    static func screenFrames() -> [CGRect] {
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0 else { return [] }
        var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
        guard CGGetActiveDisplayList(count, &ids, &count) == .success else { return [] }
        return ids.prefix(Int(count)).map { CGDisplayBounds($0) }
    }

    /// The focused accessibility element, when it belongs to the front app.
    static func focusedElement() -> AXUIElement? {
        guard AXIsProcessTrusted() else { return nil }
        let sys = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(sys, 0.4)
        var ref: CFTypeRef?
        guard AXUIElementCopyAttributeValue(sys, kAXFocusedUIElementAttribute as CFString, &ref) == .success,
              let r = ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return nil }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        var pid: pid_t = 0
        guard AXUIElementGetPid(el, &pid) == .success, pid == NSWorkspace.shared.frontmostApplication?.processIdentifier else { return nil }
        return el
    }

    /// The front app's focused element, when it is one: what Enter or Space would press.
    func focused() -> HitInfo? {
        guard let el = RealLiveBackend.focusedElement() else { return nil }
        var pid: pid_t = 0
        guard AXUIElementGetPid(el, &pid) == .success else { return nil }
        var label = RealLiveBackend.string(el, kAXTitleAttribute)
        if label.isEmpty { label = RealLiveBackend.string(el, kAXDescriptionAttribute) }
        return HitInfo(role: RealLiveBackend.string(el, kAXRoleAttribute), title: String(label.prefix(120)), pid: pid,
                       bundleID: bundleID(pid: pid), subrole: RealLiveBackend.string(el, kAXSubroleAttribute))
    }

    // MARK: input

    private func post(_ e: CGEvent?) {
        e?.post(tap: .cghidEventTap)
        lock.lock(); lastOwnPost = ProcessInfo.processInfo.systemUptime; lock.unlock()
    }

    private func mouse(_ type: CGEventType, _ p: CGPoint, _ b: CGMouseButton, clicks: Int = 1) {
        let e = CGEvent(mouseEventSource: CGEventSource(stateID: .combinedSessionState), mouseType: type,
                        mouseCursorPosition: p, mouseButton: b)
        e?.setIntegerValueField(.mouseEventClickState, value: Int64(clicks))
        fx.pointer(p, down: type == .leftMouseDown || type == .rightMouseDown)
        post(e)
    }

    func perform(_ op: LiveOp) -> String? {
        guard AXIsProcessTrusted() else { return "no_accessibility" }
        announce(op)      // visible effects only: nothing here waits, and nothing here decides
        switch op {
        case .click(let p, let button, let count):
            showRing(at: p)
            let (down, up, b): (CGEventType, CGEventType, CGMouseButton) = button == .right
                ? (.rightMouseDown, .rightMouseUp, .right) : (.leftMouseDown, .leftMouseUp, .left)
            mouse(.mouseMoved, p, b)
            usleep(40_000)
            for i in 1...max(1, min(count, 3)) {
                mouse(down, p, b, clicks: i)
                usleep(30_000)
                mouse(up, p, b, clicks: i)
                usleep(60_000)
            }
        case .drag(let a, let z):
            showRing(at: a)
            mouse(.mouseMoved, a, .left)
            usleep(40_000)
            mouse(.leftMouseDown, a, .left)
            for i in 1...12 {
                let t = CGFloat(i) / 12
                mouse(.leftMouseDragged, CGPoint(x: a.x + (z.x - a.x) * t, y: a.y + (z.y - a.y) * t), .left)
                usleep(16_000)
            }
            mouse(.leftMouseUp, z, .left)
        case .scroll(let p, let dy, let dx):
            mouse(.mouseMoved, p, .left)
            usleep(30_000)
            let e = CGEvent(scrollWheelEvent2Source: CGEventSource(stateID: .combinedSessionState), units: .line,
                            wheelCount: 2, wheel1: Int32(-max(-50, min(50, dy))), wheel2: Int32(-max(-50, min(50, dx))), wheel3: 0)
            post(e)
        case .type(let text):
            // 12/17: with Zhuyin on, every chunk became Zhuyin letters and nothing reached the document.
            if !typesWithKeys() {
                return RealLiveBackend.insertIntoFocused(text)
            }
            let src = CGEventSource(stateID: .combinedSessionState)
            let units = Array(text.utf16)
            var i = 0
            while i < units.count {
                var chunk = Array(units[i..<min(i + 16, units.count)])
                // Never split a surrogate pair across two events.
                if let last = chunk.last, UTF16.isLeadSurrogate(last), i + chunk.count < units.count {
                    chunk.append(units[i + chunk.count])
                }
                for down in [true, false] {
                    let e = CGEvent(keyboardEventSource: src, virtualKey: 0, keyDown: down)
                    chunk.withUnsafeBufferPointer { e?.keyboardSetUnicodeString(stringLength: chunk.count, unicodeString: $0.baseAddress) }
                    post(e)
                }
                i += chunk.count
                usleep(12_000)
            }
        case .key(let flags, let code):
            let src = CGEventSource(stateID: .combinedSessionState)
            for down in [true, false] {
                let e = CGEvent(keyboardEventSource: src, virtualKey: code, keyDown: down)
                e?.flags = flags
                post(e)
                usleep(20_000)
            }
        case .press(let ref, _):
            let el = ref as! AXUIElement  // swiftlint:disable:this force_cast
            guard AXUIElementPerformAction(el, kAXPressAction as CFString) == .success else { return "element_failed" }
        case .setText(let ref, let text, _):
            let el = ref as! AXUIElement  // swiftlint:disable:this force_cast
            guard AXUIElementSetAttributeValue(el, kAXValueAttribute as CFString, text as CFString) == .success else {
                return "element_failed"
            }
        case .open(let bundleID):
            guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundleID) else { return "app_not_found" }
            let sem = DispatchSemaphore(value: 0)
            var failed = false
            NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration()) { app, err in
                failed = err != nil
                // macOS may keep the person's app in front (cooperative activation); ask once more. Whether it
                // worked is checked by the caller against the front app, not assumed.
                app?.activate(options: [.activateAllWindows])
                sem.signal()
            }
            _ = sem.wait(timeout: .now() + 5)
            if failed { return "app_not_found" }
            glowFrontWindow(of: bundleID)
        }
        return nil
    }

    // MARK: what a step shows

    /// Every performed step shows itself: the screen frame pulses, the banner says what it is for a moment, and where the target's
    /// place is known the glow lands there. Called on the stepping thread; each part hands over to the main thread or a
    /// background queue, so the step never waits for any of it.
    private func announce(_ op: LiveOp) {
        fx.pulse()
        let zh = StepNote.isChinese(Locale.preferredLanguages)
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            let phrase = StepNote.phrase(op.noteKind, app: stepAppName(op), zh: zh)
            DispatchQueue.main.async { [banner = self.banner] in banner.note(phrase) }
        }
        switch op {
        case .click, .drag, .scroll, .open:
            break     // the pointer posts show their own glow; an open glows once the app is up
        case .press(_, let frame), .setText(_, _, let frame):
            // Where the last look saw the element: nothing asks the app now, so the step's own call to it is left alone
            // (its timeout, its answer), and an element the step makes vanish still shows where it was.
            glow(frame)
        case .type, .key:
            DispatchQueue.global(qos: .utility).async { [self] in
                glow(RealLiveBackend.focusedElement().flatMap { RealLiveBackend.frame($0) })
            }
        }
    }

    /// The app a step acts in, as macOS names it: for a click, drag or scroll the app under the point (it need not be the front
    /// one), for a pressed or filled element its own app (a local lookup, no message to the app), for typing and keys the
    /// front app, for an open the app being opened. Called off the main thread.
    private func stepAppName(_ op: LiveOp) -> String? {
        func name(_ pid: pid_t) -> String? { NSRunningApplication(processIdentifier: pid)?.localizedName }
        switch op {
        case .open(let id):
            return RealLiveBackend.appName(bundleID: id)
        case .click(let p, _, _), .drag(let p, _), .scroll(let p, _, _):
            return hitTest(p).flatMap { name($0.pid) }
        case .press(let ref, _), .setText(let ref, _, _):
            var pid: pid_t = 0
            return AXUIElementGetPid(ref as! AXUIElement, &pid) == .success ? name(pid) : nil  // swiftlint:disable:this force_cast
        case .type, .key:
            return NSWorkspace.shared.frontmostApplication?.localizedName
        }
    }

    /// The localized name of the app for a bundle id, as macOS gives it (a running copy first, else the installed one).
    static func appName(bundleID id: String) -> String? {
        if let n = NSRunningApplication.runningApplications(withBundleIdentifier: id).first?.localizedName { return n }
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) else { return nil }
        let shown = FileManager.default.displayName(atPath: url.path)
        return shown.hasSuffix(".app") ? String(shown.dropLast(4)) : shown
    }

    private func glow(_ frame: CGRect?) {
        guard let f = frame, let c = FxRules.glowCentre(of: f, screens: RealLiveBackend.screenFrames()) else { return }
        fx.glow(at: c)
    }

    /// After an open: the glow lands in the middle of that app's front window when it can be read within about a second.
    /// Best effort, in the background; nothing happens when it cannot be read.
    private func glowFrontWindow(of bundleID: String) {
        DispatchQueue.global(qos: .utility).async { [self] in
            let deadline = Date().addingTimeInterval(1)
            repeat {
                if let app = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).first {
                    let ax = AXUIElementCreateApplication(app.processIdentifier)
                    AXUIElementSetMessagingTimeout(ax, 0.3)
                    for name in [kAXFocusedWindowAttribute, kAXMainWindowAttribute] {
                        if let w = RealLiveBackend.attr(ax, name), CFGetTypeID(w) == AXUIElementGetTypeID(),
                           let f = RealLiveBackend.frame(w as! AXUIElement),  // swiftlint:disable:this force_cast
                           FxRules.glowCentre(of: f, screens: RealLiveBackend.screenFrames()) != nil {
                            glow(f)
                            return
                        }
                    }
                }
                usleep(100_000)
            } while Date() < deadline
        }
    }

    /// A red ring where the step lands, for about half a second: the person sees what the AI is doing. It lets clicks
    /// through and is left out of the AI's picture (the helper's own windows are excluded from capture).
    private func showRing(at p: CGPoint) {
        DispatchQueue.main.async {
            let primary = NSScreen.screens.first?.frame.height ?? 0
            let size: CGFloat = 36
            let rect = NSRect(x: p.x - size / 2, y: primary - p.y - size / 2, width: size, height: size)
            let ring = NSPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            ring.isOpaque = false
            ring.backgroundColor = .clear
            ring.level = .statusBar
            ring.ignoresMouseEvents = true
            ring.hasShadow = false
            let view = NSView(frame: NSRect(x: 0, y: 0, width: size, height: size))
            view.wantsLayer = true
            view.layer?.cornerRadius = size / 2
            view.layer?.borderWidth = 3
            view.layer?.borderColor = NSColor.systemRed.cgColor
            ring.contentView = view
            ring.orderFrontRegardless()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { ring.orderOut(nil) }
        }
        usleep(120_000)
    }

    func secondsSinceInput() -> TimeInterval {
        let types: [CGEventType] = [.mouseMoved, .leftMouseDown, .rightMouseDown, .keyDown, .scrollWheel, .leftMouseDragged]
        return types.map { CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: $0) }.min() ?? 1e9
    }

    func secondsSinceOwnPost() -> TimeInterval {
        lock.lock(); defer { lock.unlock() }
        return lastOwnPost == 0 ? 1e9 : ProcessInfo.processInfo.systemUptime - lastOwnPost
    }

    /// The helper's visible panels (approvals, hand-overs, and the banner's Stop button panels), in global Core Graphics
    /// points. The AI's pointer steps never land on one: only the person clicks those. The banner's text panels are left out:
    /// they let clicks through.
    func ownPanelFrames() -> [CGRect] {
        let read: () -> [CGRect] = { [banner = self.banner] in
            let primary = NSScreen.screens.first?.frame.height ?? 0
            var windows = NSApp.windows.filter { $0.isVisible && $0 is FloatingPanel }
            for b in banner.stopPanels where b.isVisible && !windows.contains(b) { windows.append(b) }
            return windows.map { PanelOcclusion.toCoreGraphics(appKitRect: $0.frame, primaryHeight: primary) }
        }
        if Thread.isMainThread { return read() }
        var out: [CGRect] = []
        DispatchQueue.main.sync { out = read() }
        return out
    }

    func setFx(cursor: Bool, screen: Bool) { fx.configure(cursor: cursor, screen: screen) }

    func setBanner(_ on: Bool) {
        fx.setActive(on)
        DispatchQueue.main.async { [banner = self.banner] in
            banner.hide()
            if on { banner.show() }
        }
    }

    func setWaiting(_ text: String?) {
        DispatchQueue.main.async { [banner = self.banner] in banner.waiting(text) }
    }

    /// Only ever called for the person's own "Grant permissions" button (Broker's `permissions` tool, rate-limited).
    func requestPermissions() {
        let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opts)
        if !CGPreflightScreenCaptureAccess() { _ = CGRequestScreenCaptureAccess() }
    }
}

/// The red banner: on every screen a click-through text panel with, at its right end, a small panel of its own holding the Stop
/// button, so the bar reads as one. It is up for the whole live session, says an AI is acting, says for about two seconds what
/// each step is (StepNote), and Stop ends every session like the stop key does.
/// Both panels are non-activating and on all spaces, so they never take focus from the person's app. Only the Stop panel takes
/// clicks (the person's own clicks on whatever is under the text go through), and only it is a FloatingPanel: so only it is one
/// of the helper's own panels that the AI's pointer steps are refused on (`stopPanels`). Main thread only.
final class LiveBanner: NSObject {
    private struct Item {
        let text: NSPanel
        let stop: FloatingPanel
        let label: NSTextField
        let button: NSButton
        let screen: NSRect
    }

    private static let height: CGFloat = 24
    private static let level = NSWindow.Level.statusBar
    private var items: [Item] = []
    private var generation = 0
    private var normal = ""
    /// The persistent "the AI is waiting" phrase while it is on (voice mode); a step's phrase takes over from it for good.
    private var waitingText: String?

    /// The Stop button panels, the only part of the banner that takes clicks.
    var stopPanels: [NSPanel] { items.map { $0.stop } }

    private static func configure(_ p: NSPanel) {
        p.isOpaque = false
        p.backgroundColor = NSColor.systemRed.withAlphaComponent(0.85)
        p.level = level
        p.hasShadow = false
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
    }

    func show() {
        hide()
        let zh = StepNote.isChinese(Locale.preferredLanguages)
        normal = StepNote.normalText(zh: zh)
        waitingText = nil
        for screen in NSScreen.screens {
            let t = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 100, height: LiveBanner.height),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            LiveBanner.configure(t)
            t.ignoresMouseEvents = true
            let s = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: 60, height: LiveBanner.height),
                                  styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            LiveBanner.configure(s)
            let label = NSTextField(labelWithString: normal)
            label.font = .boldSystemFont(ofSize: 12)
            label.textColor = .white
            let button = FirstClickButton(title: StepNote.stopLabel(zh: zh), target: self, action: #selector(stopClicked))
            button.isBordered = false
            button.wantsLayer = true
            button.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.28).cgColor
            button.layer?.cornerRadius = 4
            button.attributedTitle = NSAttributedString(string: button.title, attributes: [
                .font: NSFont.boldSystemFont(ofSize: 12), .foregroundColor: NSColor.white])
            button.keyEquivalent = ""
            t.contentView?.addSubview(label)
            s.contentView?.addSubview(button)
            let item = Item(text: t, stop: s, label: label, button: button, screen: screen.frame)
            items.append(item)
            layout(item, text: normal)
            t.orderFrontRegardless()
            s.orderFrontRegardless()
        }
    }

    func hide() {
        generation += 1
        waitingText = nil
        items.forEach { $0.text.orderOut(nil); $0.stop.orderOut(nil) }
        items = []
    }

    /// Says `text` for `StepNote.seconds`, then the normal text again. A newer step replaces it and restarts the time.
    func note(_ text: String) {
        guard !items.isEmpty else { return }
        generation += 1
        let mine = generation
        waitingText = nil
        items.forEach { layout($0, text: text) }
        DispatchQueue.main.asyncAfter(deadline: .now() + StepNote.seconds) { [weak self] in
            guard let self = self, self.generation == mine else { return }
            self.items.forEach { self.layout($0, text: self.normal) }
        }
    }

    /// Says `text` until a step's phrase or `waiting(nil)` replaces it; nil: the normal text again (when it was waiting).
    func waiting(_ text: String?) {
        guard !items.isEmpty else { return }
        if let t = text {
            generation += 1                      // a step phrase's pending return to the normal text must not undo this
            waitingText = t
            items.forEach { layout($0, text: t) }
        } else if waitingText != nil {
            waitingText = nil
            items.forEach { layout($0, text: normal) }
        }
    }

    /// The text panel is as wide as its text; the Stop panel sits against its right edge, and the pair is centred at the top of
    /// the screen. A new text width moves both.
    private func layout(_ item: Item, text: String) {
        item.label.stringValue = text
        let size = item.label.fittingSize
        let h = LiveBanner.height
        let textW = 14 + size.width + 8
        let btnW = item.button.attributedTitle.size().width + 16, btnH: CGFloat = 18
        let stopW = btnW + 8
        let x = item.screen.midX - (textW + stopW) / 2, y = item.screen.maxY - h - 30
        item.label.frame = NSRect(x: 14, y: (h - size.height) / 2, width: size.width, height: size.height)
        item.button.frame = NSRect(x: 0, y: (h - btnH) / 2, width: btnW, height: btnH)
        item.text.setFrame(NSRect(x: x, y: y, width: textW, height: h), display: true)
        item.stop.setFrame(NSRect(x: x + textW, y: y, width: stopW, height: h), display: true)
    }

    @objc func stopClicked() { bannerStopAction?() }
}
