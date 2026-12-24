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

/// Where to read page addresses: what is at a point, an element from a look, or the focused field.
enum PageTarget {
    case point(CGPoint)
    case element(AnyObject)
    case focus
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
    /// The title is a bare text on the page, not a control's name (LiveRules.pressed): it decides, but is not logged.
    var fromText: Bool = false
    /// The names under the control's own (LiveRules.pressed): each is judged like the title.
    var inner: [String] = []
    var names: [String?] { [title] + inner }
    /// The first characters of the focused field's value, to tell an address that runs code. Never logged or sent.
    var valueHead: String = ""
    /// A "Continue" on another service's sign-in page (LiveRules.isConsentPage): it hands out access.
    var consent: Bool = false
    /// The focus is a web area that can be edited (LiveRules.editableArea). Only the focus is read for it; not read: false.
    var editable: Bool = false
}

/// What a step carries besides its op, from the request side (Broker): where it lands, the hit that was checked (or that the
/// person approved) there, and the app it acts in. The backend glides the pointer to `point`, hit-tests it again on arrival and
/// acts only if it is the same, and names the app in the banner from `appPid` / `appBundleID`: it looks nothing up under the pointer.
struct StepContext: Equatable {
    /// Where a pointer step lands (a click, a drag's start, a scroll), or an element's centre (press, set_text); nil for the rest.
    var point: CGPoint? = nil
    /// What is at `point` as the request side read it: role, title and app are compared again once the pointer has arrived.
    var expected: HitInfo? = nil
    var appPid: Int32? = nil
    var appBundleID: String? = nil
    /// What the AI says this step is for, already cleaned (StepNote.intent). Shown in the banner under "AI says"; decides nothing.
    var intent: String? = nil
    /// When the person allowed this step (system uptime); nil when it was not asked.
    var answeredAt: TimeInterval? = nil
    /// How typed text went in and whether it arrived: filled in by `perform` (LiveTyping.swift).
    var typing = TypingNote()
    /// A background step (press or set_text only): no pointer, no effect on the screen, nothing brought forward. The element is
    /// read again right before (its role and name must still be `expected`'s) and a set text is read back.
    var background = false

    /// The app's name for the banner: from the pid the request side read, else from its bundle id; nil when neither names one.
    func appName(pidName: (Int32) -> String?, bundleName: (String) -> String?) -> String? {
        if let pid = appPid, let n = pidName(pid) { return n }
        if let id = appBundleID, !id.isEmpty { return bundleName(id) }
        return nil
    }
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
    case press(AnyObject, CGRect)              // the element, and where the last look saw it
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

    /// ShellBot's own bundle id (and the ids under it, as `isBlocked` reads them). Only used to pick which refusal text the AI gets
    /// after the person switched ShellBot's tab by voice; it never decides whether a step is refused.
    static let shellBotPrefix = "com.h2ocloud.shellframe"

    static func isShellBot(bundleID: String?) -> Bool {
        guard let id = bundleID?.lowercased() else { return false }
        return id == shellBotPrefix || id.hasPrefix(shellBotPrefix)
    }

    /// Known apps by kind. Anything else is general. A wrong "general" costs a missing extra question, so the lists
    /// lean wide.
    static let communication = ["com.apple.mail", "com.apple.mobilesms", "com.apple.facetime", "com.tinyspeck.slackmacgap",
                                "jp.naver.line.mac", "ru.keepcoder.telegram", "org.telegram", "net.whatsapp.whatsapp",
                                "desktop.whatsapp", "com.microsoft.teams", "com.microsoft.teams2", "com.hnc.discord",
                                "com.microsoft.outlook", "us.zoom.xos", "com.google.chat", "com.readdle.smartemail"]
    static let browsers = ["com.apple.safari", "com.google.chrome", "org.mozilla.firefox", "com.microsoft.edgemac",
                           "company.thebrowser.browser", "com.brave.browser", "com.operasoftware.opera", "com.vivaldi.vivaldi",
                           "com.openai.atlas", "ai.perplexity.comet",
                           // and ones no list had (12/24); any other app that opens https links counts too (WebOpeners)
                           "org.chromium.chromium", "company.thebrowser.dia", "com.kagi.kagimacos", "app.zen-browser.zen",
                           "com.duckduckgo.macos.browser", "org.mozilla.nightly", "org.torproject.torbrowser", "net.imput.helium",
                           "com.sigmaos.sigmaos.macos", "io.gitlab.librewolf-community", "net.waterfox.waterfox", "one.ablaze.floorp",
                           "ru.yandex.desktop.yandex-browser"]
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
                             "ai.perplexity.mac", "com.google.android.studio", "com.google.antigravity", "com.anysphere.", "com.meta.endo",
                             // database clients: a line there changes or deletes data
                             "org.jkiss.dbeaver", "com.neo4j.", "com.tinyapp.tableplus", "com.sequel-ace.", "com.sequelpro.",
                             "com.oracle.workbench.mysqlworkbench", "com.oracle.sqldeveloper",
                             // macOS's own questions (a permission, opening a downloaded app): always the person's
                             "com.apple.usernotificationcenter", "com.apple.coreservices.uiagent", "com.apple.coreservicesuiagent"]

    static func category(bundleID: String?) -> Category {
        guard let id = bundleID?.lowercased() else { return .general }
        func has(_ list: [String]) -> Bool { list.contains { id == $0 || id.hasPrefix($0 + ".") || id.hasPrefix($0) } }
        if has(communication) { return .communication }
        if has(browsers) { return .browser }
        if has(fileManagers) { return .fileManager }
        if has(finance) { return .finance }
        if has(powerTools) { return .powerTool }
        if WebOpeners.shared.contains(id) { return .browser }
        return .general
    }

    static func listedBrowser(_ id: String) -> Bool {
        browsers.contains { id == $0 || id.hasPrefix($0 + ".") || id.hasPrefix($0) }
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
        // terminal) runs, and the irreversible ones ask in every app. Finance apps never get here (refused before the tier).
        if free && action != .read {
            if stillAsksWhenFree(category: category, role: role, title: title, keys: keys, commit: commit) { return .L3 }
            return t == .L3 ? (action == .coordinate ? .L2F : .L2) : t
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

    /// The person is typing right now, so the input source is not touched. The mouse does not count, and in a step the person allowed
    /// nothing before the answer does: a click on Allow, or the key that pressed it, comes a moment before the step runs.
    static func personTyping(secondsSinceKey: TimeInterval, secondsSinceOwnPost: TimeInterval, secondsSinceAnswer: TimeInterval?) -> Bool {
        personActive(secondsSinceInput: secondsSinceKey, secondsSinceOwnPost: secondsSinceOwnPost) && secondsSinceKey < (secondsSinceAnswer ?? .infinity)
    }

    /// After the pointer has arrived: nil when the step may go on, "screen_changed" when what is at the target is no longer what
    /// was checked (role, title or app differ, or nothing can be read there now). Nothing expected: nothing to compare.
    static func arrivalProblem(expected: HitInfo?, now: HitInfo?) -> String? {
        guard let before = expected else { return nil }
        guard let n = now, n.role == before.role, n.title == before.title, n.bundleID == before.bundleID else { return "screen_changed" }
        return nil
    }

    /// The person moved the mouse or typed after the glide began: some input is newer than the glide's start. A warp is not an
    /// input event, so the glide itself never counts, and neither does an input older than the glide (the helper's own last click).
    static let glideGrace: TimeInterval = 0.02
    static func personMovedDuringGlide(secondsSinceInput: TimeInterval, glideElapsed: TimeInterval) -> Bool {
        glideElapsed > glideGrace && secondsSinceInput < glideElapsed - glideGrace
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
    func elements(within display: CGRect, limit: Int) -> (title: String, items: [LiveElement])
    func ocr(_ frame: LiveFrame) -> [(text: String, rect: CGRect)]
    func hitTest(_ p: CGPoint) -> HitInfo?
    /// Waits until the approval window that was just answered is off the screen (HelperWindows.gone); false when it stays.
    func approvalWindowGone() -> Bool
    /// During a live session: when a browser that keeps its pages' elements closed is in front, have it open them. `wait`: the
    /// first time, give it up to `RealLiveBackend.pageWait` until a page can be read.
    func openPageNames(wait: Bool)
    /// An app that is a web page inside (LiveRules.isWebApp).
    func isWebApp(_ bundleID: String?) -> Bool
    /// A listed element's role and name as they are now (nil: it is gone).
    func reread(_ e: LiveElement) -> LiveElement?
    /// The title of the window a listed element is in (a background step's window says which mail, which page).
    func windowTitle(_ ref: AnyObject?) -> String?
    /// The front app's focused element (nil when there is none, or it belongs to another app).
    func focused() -> HitInfo?
    /// Is this listed element a "Continue" on a sign-in page (`HitInfo.consent`)?
    func consents(_ ref: AnyObject?) -> Bool
    /// The address of every page around a target, the innermost first (a frame, then the page it is in); nil when nothing can
    /// be read there. Only compared with the internal sites list, never kept or logged.
    func pageAddresses(_ target: PageTarget) -> [String]?
    /// Background mode: the pid of a running app with this bundle id (nil: not running).
    func pid(bundleID: String) -> Int32?
    /// Background mode: the elements of one app's own window (its focused or main window), wherever it is and whatever covers it.
    func appElements(pid: Int32, limit: Int) -> (title: String, items: [LiveElement])
    /// Background mode: what kind of thing has the focus inside this app, in front or not (nil: it cannot be read). No name, no text.
    func appFocus(pid: Int32) -> (role: String, editable: Bool)?
    /// Background mode: have this browser (by pid, in front or not) open its pages' elements, as openPageNames does for the front one.
    func openPageNames(pid: Int32, wait: Bool)
    func bundleID(pid: Int32) -> String?
    /// Performs the step: a pointer or element step first glides the pointer to `context.point` and checks the target once more.
    func perform(_ op: LiveOp, context: StepContext) -> String?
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
    /// The AI's cursor, the field outline and the screen frame: the person sees whose pointer it is (Fx.swift).
    private let fx = FxOverlay()
    private let queue = DispatchQueue(label: "shellbot.computer.live")
    let pages = PageNames()
    let source = PlainKeys()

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

    static func inputSourceType() -> String? {
        guard let src = TISCopyCurrentKeyboardInputSource()?.takeRetainedValue(),
              let raw = TISGetInputSourceProperty(src, kTISPropertyInputSourceType) else { return nil }
        return Unmanaged<CFString>.fromOpaque(raw).takeUnretainedValue() as String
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

    static func string(_ el: AXUIElement, _ name: String) -> String {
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
        return list(pid: app.processIdentifier, display: display, limit: limit, menuBar: true)
    }

    func pid(bundleID: String) -> Int32? {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundleID).first { !$0.isTerminated }?.processIdentifier
    }

    func appElements(pid: Int32, limit: Int) -> (title: String, items: [LiveElement]) {
        guard AXIsProcessTrusted(), pid > 0 else { return ("", []) }
        return list(pid: pid, display: nil, limit: limit, menuBar: false)
    }

    func appFocus(pid: Int32) -> (role: String, editable: Bool)? {
        guard AXIsProcessTrusted(), pid > 0 else { return nil }
        let app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, 0.4)
        var ref: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXFocusedUIElementAttribute as CFString, &ref) == .success,
              let r = ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return nil }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        let role = RealLiveBackend.string(el, kAXRoleAttribute)
        return role.isEmpty ? nil : (role, RealLiveBackend.editable(el, role: role))
    }

    /// Whether a web area's value can be set; any error reads as not editable.
    static func editable(_ el: AXUIElement, role: String) -> Bool {
        guard role == "AXWebArea" else { return false }
        var settable = DarwinBoolean(false)
        let read = AXUIElementIsAttributeSettable(el, kAXValueAttribute as CFString, &settable) == .success
        return LiveRules.editableArea(role: role, settable: read ? settable.boolValue : nil)
    }

    func openPageNames(pid: Int32, wait: Bool) {
        WebOpeners.shared.refreshIfStale()
        guard AXIsProcessTrusted(), let app = NSRunningApplication(processIdentifier: pid), LiveRules.opensOnRequest(bundleID: app.bundleIdentifier) else { return }
        guard pages.open(pid), wait else { return }
        let deadline = Date().addingTimeInterval(RealLiveBackend.pageWait)
        while Date() < deadline && pages.active && !RealLiveBackend.showsPage(pid) { usleep(150_000) }
    }

    /// The elements of `pid`'s focused (else main) window, within `display` when one is given; its menu bar first if asked.
    private func list(pid: pid_t, display: CGRect?, limit: Int, menuBar: Bool) -> (title: String, items: [LiveElement]) {
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.4)
        var out: [LiveElement] = []
        @discardableResult
        func consider(_ el: AXUIElement) -> String {
            let role = RealLiveBackend.string(el, kAXRoleAttribute)
            if RealLiveBackend.actionable.contains(role), let f = RealLiveBackend.frame(el), f.width >= 2, f.height >= 2,
               display.map({ $0.intersects(f) }) ?? true {
                let label = RealLiveBackend.label(el)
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
        if menuBar, let bar = RealLiveBackend.attr(root, kAXMenuBarAttribute), CFGetTypeID(bar) == AXUIElementGetTypeID() {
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

    /// How long a browser may take to open its pages (measured: 2.3 s).
    static let pageWait: TimeInterval = 5

    func openPageNames(wait: Bool) {
        WebOpeners.shared.refreshIfStale()
        guard AXIsProcessTrusted(), let app = NSWorkspace.shared.frontmostApplication, LiveRules.opensOnRequest(bundleID: app.bundleIdentifier) else { return }
        guard pages.open(app.processIdentifier), wait else { return }
        let deadline = Date().addingTimeInterval(RealLiveBackend.pageWait)
        while Date() < deadline && pages.active && !RealLiveBackend.showsPage(app.processIdentifier) { usleep(150_000) }
    }

    /// The front window has a page with something in it that can be read.
    private static func showsPage(_ pid: pid_t) -> Bool {
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 0.4)
        guard let w = attr(root, kAXFocusedWindowAttribute) ?? attr(root, kAXMainWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() else { return false }
        var queue = [w as! AXUIElement]  // swiftlint:disable:this force_cast
        var visited = 0
        while !queue.isEmpty && visited < 400 {
            let el = queue.removeFirst()
            visited += 1
            let kids = attr(el, kAXChildrenAttribute) as? [AXUIElement] ?? []
            if string(el, kAXRoleAttribute) == "AXWebArea" && !kids.isEmpty { return true }
            queue.append(contentsOf: kids.prefix(100))
        }
        return false
    }

    func isWebApp(_ bundleID: String?) -> Bool {
        guard let id = bundleID, !id.isEmpty else { return false }
        let at = NSRunningApplication.runningApplications(withBundleIdentifier: id).compactMap { $0.bundleURL }
        return LiveRules.isWebApp(bundleID: id, frameworks: at.flatMap {
            (try? FileManager.default.contentsOfDirectory(atPath: $0.path + "/Contents/Frameworks")) ?? []
        })
    }

    func windowTitle(_ ref: AnyObject?) -> String? {
        guard let r = ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return nil }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        AXUIElementSetMessagingTimeout(el, 0.4)
        guard let w = RealLiveBackend.attr(el, kAXWindowAttribute), CFGetTypeID(w) == AXUIElementGetTypeID() else { return nil }
        let t = RealLiveBackend.string(w as! AXUIElement, kAXTitleAttribute)  // swiftlint:disable:this force_cast
        return t.isEmpty ? nil : t
    }

    func reread(_ e: LiveElement) -> LiveElement? {
        guard let r = e.ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return nil }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        let role = RealLiveBackend.string(el, kAXRoleAttribute)
        guard !role.isEmpty else { return nil }
        return LiveElement(role: role, title: String(RealLiveBackend.label(el).prefix(80)), value: "", frame: e.frame, pid: e.pid, ref: r,
                           subrole: RealLiveBackend.string(el, kAXSubroleAttribute))
    }

    private static func label(_ el: AXUIElement) -> String {
        for name in [kAXTitleAttribute, kAXDescriptionAttribute, "AXPlaceholderValue"] {
            let s = string(el, name)
            if !s.isEmpty { return s }
        }
        return ""
    }

    func approvalWindowGone() -> Bool { HelperWindows.gone() }

    func hitTest(_ p: CGPoint) -> HitInfo? {
        let first = hitOnce(p)
        guard LiveRules.category(bundleID: first?.bundleID) == .browser || isWebApp(first?.bundleID) else { return first }
        return LiveRules.settled(first) {
            usleep(LiveRules.settleGap)
            return hitOnce(p)
        }
    }

    private func hitOnce(_ p: CGPoint) -> HitInfo? {
        guard AXIsProcessTrusted() else { return nil }
        fx.hideOutlineNow()     // a field outline still fading from the last step must not be what the lookup finds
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

    /// The element at a point, or the control it is part of (LiveRules.pressed): read upwards only until one is found.
    private func info(_ e: AXUIElement, pid: pid_t) -> HitInfo {
        var chain: [AXNodeInfo] = []
        var cur = e
        while chain.count < LiveRules.climbLimit {
            let role = RealLiveBackend.string(cur, kAXRoleAttribute)
            if !chain.isEmpty && LiveRules.climbStops.contains(role) { break }
            var title = RealLiveBackend.string(cur, kAXTitleAttribute)
            if title.isEmpty { title = RealLiveBackend.string(cur, kAXDescriptionAttribute) }
            chain.append(AXNodeInfo(role: role, title: String(title.prefix(120)), subrole: RealLiveBackend.string(cur, kAXSubroleAttribute),
                                    text: role == "AXStaticText" ? String(RealLiveBackend.string(cur, kAXValueAttribute).prefix(120)) : ""))
            if LiveRules.pressable.contains(role) || LiveRules.textEntry.contains(role) { break }
            guard let p = RealLiveBackend.attr(cur, kAXParentAttribute), CFGetTypeID(p) == AXUIElementGetTypeID() else { break }
            cur = p as! AXUIElement  // swiftlint:disable:this force_cast
        }
        let h = LiveRules.pressed(chain)
        return HitInfo(role: h.role, title: h.title, pid: pid, bundleID: bundleID(pid: pid), subrole: h.subrole, fromText: h.fromText, inner: h.inner,
                       consent: ([h.title] + h.inner).contains { RealLiveBackend.consents(cur, role: h.role, title: $0) })
    }

    /// The page's address is looked up only for a button that says "Continue" or the like, and only compared, never kept.
    private static func consents(_ el: AXUIElement, role: String, title: String) -> Bool {
        guard LiveRules.continues(role: role, title: title) else { return false }
        var cur = el
        for _ in 0..<80 {
            guard let p = attr(cur, kAXParentAttribute), CFGetTypeID(p) == AXUIElementGetTypeID() else { return false }
            cur = p as! AXUIElement  // swiftlint:disable:this force_cast
            guard string(cur, kAXRoleAttribute) == "AXWebArea" else { continue }
            let url = attr(cur, "AXURL")
            return LiveRules.isConsentPage((url as? URL)?.absoluteString ?? (url as? String) ?? "")
        }
        return false
    }

    func pageAddresses(_ target: PageTarget) -> [String]? {
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, 0.4)
        var start: AXUIElement?
        switch target {
        case .point(let p):
            var e: AXUIElement?
            guard AXUIElementCopyElementAtPosition(system, Float(p.x), Float(p.y), &e) == .success else { return nil }
            start = e
        case .element(let r):
            guard CFGetTypeID(r) == AXUIElementGetTypeID() else { return nil }
            start = (r as! AXUIElement)  // swiftlint:disable:this force_cast
        case .focus:
            guard let f = RealLiveBackend.attr(system, kAXFocusedUIElementAttribute), CFGetTypeID(f) == AXUIElementGetTypeID() else { return nil }
            start = (f as! AXUIElement)  // swiftlint:disable:this force_cast
        }
        guard var cur = start else { return nil }
        var pid: pid_t = 0
        if AXUIElementGetPid(cur, &pid) != .success || pid == getpid() { return nil }   // the helper's own window: unread
        var out: [String] = []
        for _ in 0..<80 {
            let role = RealLiveBackend.string(cur, kAXRoleAttribute)
            if role == "AXWindow" || role == "AXApplication" { break }
            if role == "AXWebArea" {
                let url = RealLiveBackend.attr(cur, "AXURL")
                out.append((url as? URL)?.absoluteString ?? (url as? String) ?? "")
            }
            guard let p = RealLiveBackend.attr(cur, kAXParentAttribute), CFGetTypeID(p) == AXUIElementGetTypeID() else { break }
            cur = p as! AXUIElement  // swiftlint:disable:this force_cast
        }
        return out
    }

    func consents(_ ref: AnyObject?) -> Bool {
        guard let r = ref, CFGetTypeID(r) == AXUIElementGetTypeID() else { return false }
        let el = r as! AXUIElement  // swiftlint:disable:this force_cast
        var title = RealLiveBackend.string(el, kAXTitleAttribute)
        if title.isEmpty { title = RealLiveBackend.string(el, kAXDescriptionAttribute) }
        return RealLiveBackend.consents(el, role: RealLiveBackend.string(el, kAXRoleAttribute), title: title)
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

    /// The front app's focused element, when it is one: what Enter or Space would press, and the field typing goes to. A
    /// field without a title is named by its placeholder.
    func focused() -> HitInfo? {
        guard let el = RealLiveBackend.focusedElement() else { return nil }
        var pid: pid_t = 0
        guard AXUIElementGetPid(el, &pid) == .success else { return nil }
        let label = RealLiveBackend.label(el)
        let role = RealLiveBackend.string(el, kAXRoleAttribute), subrole = RealLiveBackend.string(el, kAXSubroleAttribute)
        let head = LiveRules.oneLineFields.contains(role) && subrole != "AXSecureTextField"
            ? String(RealLiveBackend.string(el, kAXValueAttribute).prefix(32)) : ""
        return HitInfo(role: role, title: String(label.prefix(120)), pid: pid, bundleID: bundleID(pid: pid), subrole: subrole, valueHead: head,
                       consent: RealLiveBackend.consents(el, role: role, title: label), editable: RealLiveBackend.editable(el, role: role))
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

    func perform(_ op: LiveOp, context: StepContext) -> String? {
        guard AXIsProcessTrusted() else { return "no_accessibility" }
        if context.background { noteOnBanner(op, context: context); return performInBackground(op, context: context) }
        announce(op, context: context)      // visible effects only: nothing here waits, and nothing here decides
        if let target = RealLiveBackend.glideTarget(op, context), let problem = approach(target, context: context) { return problem }
        switch op {
        case .click(let p, let button, let count):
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
            let front = bundleID(pid: NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0)
            let category = LiveRules.category(bundleID: front)
            let hands = RealTypingHands(readable: category != .powerTool, source: source, send: { [unowned self] in self.post($0) },
                                        running: { [unowned self] in self.streaming },
                                        busy: { [unowned self] in
                LiveRules.personTyping(secondsSinceKey: CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: .keyDown),
                                       secondsSinceOwnPost: self.secondsSinceOwnPost(),
                                       secondsSinceAnswer: context.answeredAt.map { ProcessInfo.processInfo.systemUptime - $0 })
            })
            let r = Typing.run(text, web: category == .browser || isWebApp(front), hands: hands)
            context.typing.result = r
            return r.error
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
            if let c = context.point { fx.pointer(c, down: true) }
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
        }
        return nil
    }

    /// A background step: the element read again (role and name as checked, else nothing is done), then AXPress or the value
    /// set and read back. No pointer, no effect, no key event, nothing activated.
    private func performInBackground(_ op: LiveOp, context: StepContext) -> String? {
        let ref: AnyObject
        switch op {
        case .press(let r, _), .setText(let r, _, _): ref = r
        default: return "background_unavailable"
        }
        guard CFGetTypeID(ref) == AXUIElementGetTypeID() else { return "element_failed" }
        let el = ref as! AXUIElement  // swiftlint:disable:this force_cast
        AXUIElementSetMessagingTimeout(el, 0.5)
        // The same role and name as listed (the listing's own label, cut the same way); nothing to compare with: nothing done.
        guard let e = context.expected, e.role == RealLiveBackend.string(el, kAXRoleAttribute),
              e.title == String(RealLiveBackend.label(el).prefix(80)) else { return "screen_changed" }
        switch op {
        case .press:
            guard AXUIElementPerformAction(el, kAXPressAction as CFString) == .success else { return "element_failed" }
        case .setText(_, let text, _):
            guard AXUIElementSetAttributeValue(el, kAXValueAttribute as CFString, text as CFString) == .success else { return "element_failed" }
            usleep(50_000)
            // a field that took something else (a page that rewrote it, a field that ignores a set value): it was set, so say
            // "unsure" (as typing does) and let the AI look instead of setting it again
            if RealLiveBackend.string(el, kAXValueAttribute) != text { context.typing.result = TypingResult.unsureSet }
        default: break
        }
        return nil
    }

    // MARK: the glide

    /// Where a step's pointer goes first: a click's point, a drag's start, a scroll's point, an element's centre. nil for the rest.
    static func glideTarget(_ op: LiveOp, _ context: StepContext) -> CGPoint? {
        switch op {
        case .click(let p, _, _), .scroll(let p, _, _): return p
        case .drag(let a, _): return a
        case .press, .setText: return context.point
        case .type, .key, .open: return nil
        }
    }

    /// Moves the real pointer from where it is to `target` in about 60 Hz steps, then checks that the same thing is still there.
    /// The glide only with the cursor effect on, the check always. A warp makes no mouse-moved event, so nothing under the path is hovered; the pointer is
    /// handed back to the person's mouse after every warp. With reduced motion it jumps, the overlay still shown.
    /// Returns an error code (nothing is done then): "person_active" when the person's own mouse or keyboard was used during
    /// the glide, "screen_changed" when the target is no longer what was checked.
    private func approach(_ target: CGPoint, context: StepContext) -> String? {
        /// What is at the target now must be what was checked: the glide took time, and so did the person's answer to a window.
        /// Also without a glide (effect off, or the pointer is there already): a dialog may have opened right under it.
        func changed() -> String? {
            LiveRules.arrivalProblem(expected: context.expected, now: context.expected == nil ? nil : hitTest(target))
        }
        guard fx.cursorEnabled, RealLiveBackend.screenFrames().contains(where: { $0.contains(target) }) else { return changed() }
        let from = CGEvent(source: nil)?.location ?? target
        let duration = fx.reducedMotion() ? 0 : FxRules.glideDuration(distance: hypot(target.x - from.x, target.y - from.y))
        let steps = FxRules.glideSteps(duration: duration)
        let started = ProcessInfo.processInfo.systemUptime
        func personMoved() -> Bool {
            LiveRules.personMovedDuringGlide(secondsSinceInput: secondsSinceInput(),
                                             glideElapsed: ProcessInfo.processInfo.systemUptime - started)
        }
        func warp(_ p: CGPoint) {
            CGWarpMouseCursorPosition(p)
            CGAssociateMouseAndMouseCursorPosition(1)     // at once: the person's own mouse is never held by the warp
            fx.follow(p)
        }
        guard steps > 0 else {
            warp(target)       // already there, or reduced motion: no travel, the overlay is shown
            return changed()
        }
        for i in 1...steps {
            if personMoved() { return "person_active" }
            warp(FxRules.glidePoint(from: from, to: target, t: Double(i) / Double(steps)))
            let wait = started + duration * Double(i) / Double(steps) - ProcessInfo.processInfo.systemUptime
            if wait > 0 { usleep(UInt32(wait * 1_000_000)) }
        }
        if personMoved() { return "person_active" }
        let problem = changed()        // in a browser reading it takes a moment, so the person's own mouse is asked about after it
        return personMoved() ? "person_active" : problem
    }

    // MARK: what a step shows

    /// Every performed step shows itself: the screen frame pulses, the banner says what it is for a moment, and typing or a key
    /// outlines the field it goes to. (A pointer or element step shows itself as the AI's cursor, in `approach` and `mouse`.)
    /// Called on the stepping thread; each part hands over to the main thread or a background queue, so the step never waits
    /// for any of it.
    private func announce(_ op: LiveOp, context: StepContext) {
        fx.pulse()
        noteOnBanner(op, context: context)
        switch op {
        case .type, .key:
            DispatchQueue.global(qos: .utility).async { [self] in
                outline(RealLiveBackend.focusedElement().flatMap { RealLiveBackend.frame($0) })
            }
        default:
            break
        }
    }

    /// The app a step acts in, as macOS names it: for a click, drag, scroll, press or set_text the app the request side read at
    /// the target (its pid or bundle id, from the step's context: no lookup under the pointer here), for typing and keys the
    /// front app, for an open the app being opened.
    private func stepAppName(_ op: LiveOp, context: StepContext) -> String? {
        switch op {
        case .open(let id):
            return RealLiveBackend.appName(bundleID: id)
        case .type, .key:
            return NSWorkspace.shared.frontmostApplication?.localizedName
        default:
            return context.appName(pidName: { NSRunningApplication(processIdentifier: $0)?.localizedName },
                                   bundleName: { RealLiveBackend.appName(bundleID: $0) })
        }
    }

    /// The banner's line for a step (what and in which app, with the AI's intent). Text only: no pointer, no pulse.
    private func noteOnBanner(_ op: LiveOp, context: StepContext) {
        let zh = StepNote.isChinese(Locale.preferredLanguages)
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            let phrase = StepNote.phrase(op.noteKind, app: stepAppName(op, context: context), zh: zh)
            DispatchQueue.main.async { [banner = self.banner] in banner.note(phrase, intent: context.intent) }
        }
    }

    /// The localized name of the app for a bundle id, as macOS gives it (a running copy first, else the installed one).
    static func appName(bundleID id: String) -> String? {
        if let n = NSRunningApplication.runningApplications(withBundleIdentifier: id).first?.localizedName { return n }
        guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) else { return nil }
        let shown = FileManager.default.displayName(atPath: url.path)
        return shown.hasSuffix(".app") ? String(shown.dropLast(4)) : shown
    }

    private func outline(_ frame: CGRect?) {
        guard let f = frame, FxRules.glowCentre(of: f, screens: RealLiveBackend.screenFrames()) != nil else { return }
        fx.outline(around: f)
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
        // Synchronous when it ends: the helper may exit right after.
        if on {
            pages.begin()
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in self?.openPageNames(wait: false) }
        } else {
            pages.end()
            source.putBack()
        }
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
/// button, so the bar reads as one. It is up for the whole live session. First line, bold: that an AI is acting, or what the
/// helper just did for it (StepNote), with the stop keys. Second line: what the AI says that step is for ("AI says"), until its
/// next step, and never while a window of the helper is open. Stop ends every session like the stop key does.
/// The bar has one size and one place whatever it says: no text of the AI can move the Stop button.
/// Both panels are non-activating and on all spaces, so they never take focus from the person's app. Only the Stop panel takes
/// clicks (the person's own clicks on whatever is under the text go through), and only it is a FloatingPanel: so only it is one
/// of the helper's own panels that the AI's pointer steps are refused on (`stopPanels`). Main thread only.
final class LiveBanner: NSObject {
    private struct Item {
        let text: NSPanel
        let stop: FloatingPanel
        let fact: NSTextField
        let keys: NSTextField
        let said: NSTextField
    }

    static let height: CGFloat = 44
    static let textWidth: CGFloat = 460
    private static let level = NSWindow.Level.statusBar
    /// Every space, also over an app in full screen.
    static let behavior: NSWindow.CollectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
    private var screenObserver: NSObjectProtocol?
    private var items: [Item] = []
    /// The screens it is built on again when they change; a self-test puts them far off every real screen.
    var screensNow: () -> [NSRect] = { NSScreen.screens.map { $0.frame } }
    private var generation = 0
    private var zh = false
    /// The persistent "the AI is waiting" phrase while it is on (voice mode); a step's phrase takes over from it for good.
    private var waitingText: String?

    /// The Stop button panels, the only part of the banner that takes clicks.
    var stopPanels: [NSPanel] { items.map { $0.stop } }

    /// The red ground of one panel, round only on the bar's outer side: the two panels meet in a straight line and read as one.
    private final class Ground: NSView {
        var roundLeft = true
        override func draw(_ dirtyRect: NSRect) {
            let r: CGFloat = 10, b = bounds
            let whole = NSRect(x: roundLeft ? b.minX : b.minX - r, y: b.minY, width: b.width + r, height: b.height)
            NSBezierPath(rect: b).addClip()
            NSColor.systemRed.withAlphaComponent(0.88).setFill()
            NSBezierPath(roundedRect: whole, xRadius: r, yRadius: r).fill()
        }
    }

    private static func configure(_ p: NSPanel, roundLeft: Bool) {
        p.isOpaque = false
        p.backgroundColor = .clear
        p.level = level
        p.hasShadow = false
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.collectionBehavior = LiveBanner.behavior
        p.canHide = false                           // "Hide Others" leaves it
        let ground = Ground(frame: p.contentView?.bounds ?? .zero)
        ground.roundLeft = roundLeft
        ground.autoresizingMask = [.width, .height]
        p.contentView?.addSubview(ground)
    }

    private static func line(_ font: NSFont, _ frame: NSRect, right: Bool = false) -> NSTextField {
        let l = NSTextField(labelWithString: "")
        l.font = font
        l.textColor = .white
        l.lineBreakMode = .byTruncatingTail
        l.alignment = right ? .right : .left
        l.clipsToBounds = true                   // nothing a line holds is drawn outside it
        l.frame = frame
        return l
    }

    func show() { show(zh: StepNote.isChinese(Locale.preferredLanguages), screens: NSScreen.screens.map { $0.frame }) }

    func show(zh chinese: Bool, screens: [NSRect]) {
        hide()
        zh = chinese
        HelperWindows.onChange = { [weak self] in self?.windowsChanged() }
        let h = LiveBanner.height
        for screen in screens {
            let t = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 100, height: h),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            LiveBanner.configure(t, roundLeft: true)
            t.ignoresMouseEvents = true
            let s = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: 60, height: h),
                                  styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            LiveBanner.configure(s, roundLeft: false)
            let button = FirstClickButton(title: StepNote.stopLabel(zh: zh), target: self, action: #selector(stopClicked))
            button.isBordered = false
            button.wantsLayer = true
            button.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.28).cgColor
            button.layer?.cornerRadius = 6
            button.attributedTitle = NSAttributedString(string: button.title, attributes: [
                .font: NSFont.boldSystemFont(ofSize: 12), .foregroundColor: NSColor.white])
            button.keyEquivalent = ""
            // Every size and place is fixed here, once; what is said later changes neither.
            let inner = min(LiveBanner.textWidth, (screen.width * 0.6).rounded(.down)), textW = 14 + inner + 12
            let btnW = (button.attributedTitle.size().width + 18).rounded(.up), btnH: CGFloat = 24, stopW = btnW + 10
            let small = NSFont.systemFont(ofSize: 11)
            let keysW = min((StepNote.stopKeys(zh: zh) as NSString).size(withAttributes: [.font: small]).width.rounded(.up) + 6, inner / 2)
            let fact = LiveBanner.line(.boldSystemFont(ofSize: 13), NSRect(x: 14, y: 0, width: inner - keysW - 8, height: 17))
            let keys = LiveBanner.line(small, NSRect(x: 14 + inner - keysW, y: 0, width: keysW, height: 15), right: true)
            let said = LiveBanner.line(.systemFont(ofSize: 13), NSRect(x: 14, y: 4, width: inner, height: 17))
            keys.stringValue = StepNote.stopKeys(zh: zh)
            [fact, keys, said].forEach { t.contentView?.addSubview($0) }
            s.contentView?.addSubview(button)
            button.frame = NSRect(x: 0, y: (h - btnH) / 2, width: btnW, height: btnH)
            let x = (screen.midX - (textW + stopW) / 2).rounded(), y = screen.maxY - h - 30
            t.setFrame(NSRect(x: x, y: y, width: textW, height: h), display: false)
            s.setFrame(NSRect(x: x + textW, y: y, width: stopW, height: h), display: false)
            items.append(Item(text: t, stop: s, fact: fact, keys: keys, said: said))
            t.orderFrontRegardless()
            s.orderFrontRegardless()
        }
        say(StepNote.normalText(zh: zh))
        // A screen plugged in, taken away or rearranged while the bar shows: built again for the screens there are now,
        // with what it said (the AI's own words are not put back).
        if screenObserver == nil {
            screenObserver = NotificationCenter.default.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
                guard let self = self, let fact = self.items.first?.fact.stringValue else { return }
                let waiting = self.waitingText
                self.show(zh: self.zh, screens: self.screensNow())
                if let w = waiting { self.waiting(w) } else { self.say(fact) }
            }
        }
    }

    func hide() {
        generation += 1
        waitingText = nil
        items.forEach { $0.text.orderOut(nil); $0.stop.orderOut(nil) }
        items = []
    }

    /// The only place that puts words in the bar.
    private func say(_ fact: String, intent: String? = nil) {
        let words = HelperWindows.open == 0 ? intent : nil
        for item in items {
            item.fact.stringValue = fact
            item.said.stringValue = words.map { StepNote.said($0, zh: zh) } ?? ""
            item.said.isHidden = words == nil
            let up: CGFloat = words == nil ? (LiveBanner.height - 17) / 2 : 22       // one line: in the middle of the bar
            item.fact.setFrameOrigin(NSPoint(x: item.fact.frame.minX, y: up))
            item.keys.setFrameOrigin(NSPoint(x: item.keys.frame.minX, y: up + 1))
        }
    }

    /// A window of the helper opened: the AI's words go at once, and they do not come back when it closes.
    private func windowsChanged() {
        guard HelperWindows.open > 0, let item = items.first, !item.said.isHidden else { return }
        say(item.fact.stringValue)
    }

    /// Shows a step: `fact` is what the helper did, `intent` what the AI says it is for (already cleaned). A newer step replaces
    /// both and restarts the time; without words of the AI the normal text is back after `StepNote.seconds`.
    func note(_ fact: String, intent: String? = nil) {
        guard !items.isEmpty else { return }
        generation += 1
        let mine = generation
        waitingText = nil
        say(fact, intent: intent)
        DispatchQueue.main.asyncAfter(deadline: .now() + (intent == nil ? StepNote.seconds : StepNote.intentSeconds)) { [weak self] in
            guard let self = self, self.generation == mine else { return }
            self.say(StepNote.normalText(zh: self.zh))
        }
    }

    /// Says `text` until a step's phrase or `waiting(nil)` replaces it; nil: the normal text again (when it was waiting).
    func waiting(_ text: String?) {
        guard !items.isEmpty else { return }
        if let t = text {
            generation += 1                      // a step phrase's pending return to the normal text must not undo this
            waitingText = t
            say(t)
        } else if waitingText != nil {
            waitingText = nil
            say(StepNote.normalText(zh: zh))
        }
    }

    /// What the banner says and where it is, for the self-test.
    var shown: [(fact: String, keys: String, said: String?, text: NSRect, stop: NSRect)] {
        items.map { ($0.fact.stringValue, $0.keys.stringValue, $0.said.isHidden ? nil : $0.said.stringValue, $0.text.frame, $0.stop.frame) }
    }

    @objc func stopClicked() { bannerStopAction?() }
}
