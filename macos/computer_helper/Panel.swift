import AppKit
import Foundation

// The approval panel. The content is a pure model (PanelModel) built only from facts the helper
// found itself; the caller's own words go in one separate, truncated, plain-text field.

struct PanelStrings: Equatable {
    let title: String
    let aiLabel: String
    let programLabel: String
    let teamLabel: String
    let unsigned: String
    let commandLabel: String
    let folderLabel: String
    let appsLabel: String
    let notInstalled: String
    let aiSaysLabel: String
    let foregroundBox: String
    let allow: String
    let deny: String
    let durationNote: String
    let unverified: String
    let sessionLabel: String
    let unusual: String

    static let en = PanelStrings(
        title: "An AI program asks to operate apps on this Mac",
        aiLabel: "AI", programLabel: "Program", teamLabel: "Signed by team",
        unsigned: "(not signed by a team)", commandLabel: "Tab command", folderLabel: "Tab folder",
        appsLabel: "Apps", notInstalled: "not found on this Mac", aiSaysLabel: "AI says:",
        foregroundBox: "Allow foreground mode (moves the pointer)", allow: "Allow", deny: "Deny",
        durationNote: "If you allow it, this lasts 15 minutes.",
        unverified: "unverified (any program could claim to be this)",
        sessionLabel: "Tab session", unusual: "unusual")

    static let zhHant = PanelStrings(
        title: "有 AI 程式要求操作這台 Mac 上的 App",
        aiLabel: "AI", programLabel: "程式", teamLabel: "簽章團隊",
        unsigned: "（沒有團隊簽章）", commandLabel: "分頁指令", folderLabel: "分頁資料夾",
        appsLabel: "App", notInstalled: "這台 Mac 上找不到", aiSaysLabel: "AI 自述：",
        foregroundBox: "允許前景模式（會移動滑鼠指標）", allow: "允許", deny: "拒絕",
        durationNote: "允許後有效 15 分鐘。",
        unverified: "未驗證（任何程式都可以冒充）",
        sessionLabel: "分頁 session", unusual: "不尋常")

    /// Chosen by the macOS preferred languages. Traditional Chinese or English; Japanese can come later.
    static func choose(languages: [String]) -> PanelStrings {
        for lang in languages {
            let l = lang.lowercased()
            if l.hasPrefix("zh") { return .zhHant }
            if l.hasPrefix("en") { return .en }
        }
        return .en
    }
}

/// What the helper found out about one app. The name comes from the helper's own lookup of the bundle id.
struct AppFact: Equatable {
    let bundleID: String
    let name: String?
}

struct PanelLine: Equatable {
    let text: String
    /// Shown in red: something the person should look at twice. A warning, not a refusal.
    let warn: Bool
}

struct PanelModel: Equatable {
    static let aiSaysLimit = 300
    static let shells: Set<String> = ["zsh", "bash", "sh", "fish"]

    let aiKind: String
    let aiPath: String
    let aiTeamID: String?
    let verified: Bool
    let sessionName: String
    let paneCommand: String
    let paneCwd: String
    let sessionNameUnusual: Bool
    let commandUnusual: Bool
    let apps: [AppFact]
    /// The only field that holds something the caller wrote.
    let aiSays: String
    let strings: PanelStrings

    static func make(caller: CallerInfo, paneFacts: PaneFacts, sessionName: String, apps: [AppFact], reason: String,
                     languages: [String]) -> PanelModel {
        PanelModel(aiKind: caller.ai.rawValue, aiPath: caller.aiPath ?? "?", aiTeamID: caller.aiTeamID,
                   verified: caller.verified, sessionName: sanitize(sessionName, limit: 80),
                   paneCommand: sanitize(paneFacts.command, limit: 400), paneCwd: sanitize(paneFacts.cwd, limit: 400),
                   sessionNameUnusual: !sessionNameIsUsual(sessionName),
                   commandUnusual: !commandIsUsual(rootPath: paneFacts.rootPath, rootArgs: paneFacts.rootArgs),
                   apps: apps, aiSays: sanitize(reason), strings: PanelStrings.choose(languages: languages))
    }

    /// ShellBot names its tabs' tmux sessions sf_s<number>.
    static func sessionNameIsUsual(_ name: String) -> Bool {
        name.range(of: "^sf_s[0-9]+$", options: .regularExpression) != nil
    }

    /// A tab normally runs a known AI program or a login shell.
    static func commandIsUsual(rootPath: String, rootArgs: [String]) -> Bool {
        if AITable.match(path: rootPath, args: { rootArgs }) != nil { return true }
        return shells.contains((rootPath as NSString).lastPathComponent)
    }

    /// Plain text only: control characters become spaces, and at most `limit` characters are kept.
    static func sanitize(_ text: String, limit: Int = aiSaysLimit) -> String {
        let cleaned = String(text.unicodeScalars.map { s -> Character in
            (s.value < 0x20 || s.value == 0x7F || (0x80...0x9F).contains(s.value) || s.value == 0x2028 || s.value == 0x2029)
                ? " " : Character(s)
        })
        return String(cleaned.prefix(limit))
    }

    /// Every line the panel shows apart from the "AI says" box.
    var factEntries: [PanelLine] {
        var lines = [
            PanelLine(text: "\(strings.aiLabel): \(aiKind)", warn: false),
            PanelLine(text: "\(strings.programLabel): \(aiPath)", warn: false),
            PanelLine(text: "\(strings.teamLabel): \(aiTeamID ?? strings.unsigned)", warn: false),
        ]
        if !verified { lines.append(PanelLine(text: "\(strings.aiLabel): \(strings.unverified)", warn: true)) }
        lines.append(PanelLine(text: "\(strings.sessionLabel): \(sessionName)" + (sessionNameUnusual ? " (\(strings.unusual))" : ""),
                               warn: sessionNameUnusual))
        lines.append(PanelLine(text: "\(strings.commandLabel): \(paneCommand)" + (commandUnusual ? " (\(strings.unusual))" : ""),
                               warn: commandUnusual))
        lines.append(PanelLine(text: "\(strings.folderLabel): \(paneCwd)", warn: false))
        for app in apps {
            lines.append(PanelLine(text: "\(strings.appsLabel): \(app.name ?? strings.notInstalled) (\(app.bundleID))", warn: false))
        }
        return lines
    }

    var factLines: [String] { factEntries.map { $0.text } }
}

enum PanelResult: Equatable {
    case allow(foreground: Bool)
    case deny
}

/// Does a click land inside a control? Both arguments are in window coordinates.
enum PanelHit {
    static func contains(locationInWindow: CGPoint, controlFrameInWindow: CGRect) -> Bool {
        controlFrameInWindow.contains(locationInWindow)
    }
}

/// One entry of the on-screen window list, in Core Graphics coordinates (origin at the top left of the primary display).
struct WindowInfo: Equatable {
    let ownerPid: Int32
    let alpha: Double
    let bounds: CGRect
}

/// Is a control covered by another program's window? The list holds the windows above the panel.
enum PanelOcclusion {
    /// A window above the panel blocks the control when another program owns it, it is not fully
    /// transparent, and it overlaps the control. `control` is in the same (Core Graphics) coordinates.
    static func blocked(windows: [WindowInfo], control: CGRect, ownPid: Int32) -> Bool {
        windows.contains { w in
            guard w.ownerPid != ownPid, w.alpha > 0 else { return false }
            let overlap = w.bounds.intersection(control)
            return !overlap.isNull && overlap.width > 0 && overlap.height > 0
        }
    }

    /// AppKit screen coordinates have their origin at the bottom left of the primary display; Core
    /// Graphics window bounds have it at the top left. `primaryHeight` is the primary display's height.
    static func toCoreGraphics(appKitRect r: CGRect, primaryHeight: CGFloat) -> CGRect {
        CGRect(x: r.origin.x, y: primaryHeight - (r.origin.y + r.size.height), width: r.size.width, height: r.size.height)
    }
}

// MARK: - AppKit

/// Never becomes key or main: the app the person is typing in keeps the keyboard, and no key press
/// (Enter, Escape, Space) can reach the panel.
final class FloatingPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
    override func keyDown(with event: NSEvent) {}
    override func performKeyEquivalent(with event: NSEvent) -> Bool { false }
}

final class FirstClickButton: NSButton {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class ApprovalPanelController: NSObject, NSWindowDelegate {
    static let allowDelay: TimeInterval = 1.0

    private let model: PanelModel
    private let onResult: (PanelResult) -> Void
    private let onIgnored: (String) -> Void
    private var panel: FloatingPanel?
    private var allowButton: FirstClickButton?
    private var denyButton: FirstClickButton?
    private var foregroundBox: NSButton?
    private var shownAt = Date.distantFuture
    private var finished = false

    init(model: PanelModel, onResult: @escaping (PanelResult) -> Void, onIgnored: @escaping (String) -> Void) {
        self.model = model
        self.onResult = onResult
        self.onIgnored = onIgnored
    }

    func show() {
        let s = model.strings
        let width: CGFloat = 540

        func label(_ text: String, bold: Bool = false, size: CGFloat = 12) -> NSTextField {
            let f = NSTextField(wrappingLabelWithString: text)
            f.font = bold ? .boldSystemFont(ofSize: size) : .systemFont(ofSize: size)
            f.isSelectable = false
            f.preferredMaxLayoutWidth = width - 40
            return f
        }

        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 20, bottom: 16, right: 20)

        stack.addArrangedSubview(label(s.title, bold: true, size: 14))
        for entry in model.factEntries {
            let l = label(entry.text)
            if entry.warn { l.textColor = .systemRed }
            stack.addArrangedSubview(l)
        }

        let saysTitle = label(s.aiSaysLabel, bold: true)
        let says = label(model.aiSays)
        let box = NSBox()
        box.boxType = .custom
        box.borderColor = .separatorColor
        box.fillColor = NSColor.controlBackgroundColor
        box.borderWidth = 1
        box.cornerRadius = 4
        box.titlePosition = .noTitle
        box.contentView = says
        box.contentViewMargins = NSSize(width: 8, height: 6)
        stack.addArrangedSubview(saysTitle)
        stack.addArrangedSubview(box)
        box.widthAnchor.constraint(equalToConstant: width - 40).isActive = true

        let fg = NSButton(checkboxWithTitle: s.foregroundBox, target: self, action: #selector(foregroundToggled))
        fg.state = .off
        foregroundBox = fg
        stack.addArrangedSubview(fg)
        stack.addArrangedSubview(label(s.durationNote, size: 11))

        let allow = FirstClickButton(title: s.allow, target: self, action: #selector(allowClicked))
        let deny = FirstClickButton(title: s.deny, target: self, action: #selector(denyClicked))
        allow.keyEquivalent = ""
        deny.keyEquivalent = ""
        allow.bezelStyle = .rounded
        deny.bezelStyle = .rounded
        allow.isEnabled = false
        allowButton = allow
        denyButton = deny
        let row = NSStackView(views: [deny, allow])
        row.orientation = .horizontal
        row.spacing = 12
        stack.addArrangedSubview(row)

        stack.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        let size = stack.fittingSize
        let height = max(size.height, 200)
        let p = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.titled, .closable, .nonactivatingPanel, .utilityWindow],
                              backing: .buffered, defer: false)
        p.title = "ShellBot Computer"
        p.isFloatingPanel = true
        p.level = .floating
        p.hidesOnDeactivate = false
        p.becomesKeyOnlyIfNeeded = true
        p.defaultButtonCell = nil
        p.delegate = self
        p.contentView = stack
        stack.frame = NSRect(x: 0, y: 0, width: width, height: height)
        p.setContentSize(NSSize(width: width, height: height))
        p.isReleasedWhenClosed = false
        center(p)
        p.orderFrontRegardless()
        panel = p
        shownAt = Date()
        NSSound(named: NSSound.Name("Glass"))?.play()
        DispatchQueue.main.asyncAfter(deadline: .now() + ApprovalPanelController.allowDelay) { [weak self] in
            self?.allowButton?.isEnabled = true
        }
    }

    /// On the screen that holds the mouse cursor.
    private func center(_ p: NSPanel) {
        let mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main ?? NSScreen.screens.first
        guard let frame = screen?.visibleFrame else { return }
        let size = p.frame.size
        p.setFrameOrigin(NSPoint(x: frame.midX - size.width / 2, y: frame.midY - size.height / 2 + frame.height / 6))
    }

    /// Only a hardware click counts. A click that an app posted (CGEventPost, accessibility,
    /// AppleScript) carries the sender's pid in the event; a real one carries 0. The event must
    /// also be a fresh left-mouse-up in this panel and inside the bounds of `control`, so a real
    /// click somewhere else in the panel cannot vouch for an accessibility press of a button.
    private func isHardwareClick(on control: NSView?) -> Bool {
        guard let control = control, let event = NSApp.currentEvent, let cg = event.cgEvent else { return false }
        guard event.type == .leftMouseUp, event.window === panel else { return false }
        guard ProcessInfo.processInfo.systemUptime - event.timestamp < 2 else { return false }
        guard PanelHit.contains(locationInWindow: event.locationInWindow,
                                controlFrameInWindow: control.convert(control.bounds, to: nil)) else { return false }
        return cg.getIntegerValueField(.eventSourceUnixProcessID) == 0
    }

    /// The panel must be visible and no other program's window may sit over the control: otherwise a
    /// transparent window drawn on top could show something else while the click lands here.
    private func isUncovered(_ control: NSView?) -> Bool {
        guard let control = control, let panel = panel, panel.occlusionState.contains(.visible) else { return false }
        let inScreen = panel.convertToScreen(control.convert(control.bounds, to: nil))
        let primary = NSScreen.screens.first?.frame.height ?? 0
        let rect = PanelOcclusion.toCoreGraphics(appKitRect: inScreen, primaryHeight: primary)
        let raw = CGWindowListCopyWindowInfo([.optionOnScreenAboveWindow], CGWindowID(panel.windowNumber)) as? [[String: Any]] ?? []
        let windows: [WindowInfo] = raw.compactMap { w in
            guard let pid = w[kCGWindowOwnerPID as String] as? Int,
                  let dict = w[kCGWindowBounds as String] as? NSDictionary,
                  let bounds = CGRect(dictionaryRepresentation: dict) else { return nil }
            return WindowInfo(ownerPid: Int32(pid), alpha: (w[kCGWindowAlpha as String] as? Double) ?? 1, bounds: bounds)
        }
        return !PanelOcclusion.blocked(windows: windows, control: rect, ownPid: getpid())
    }

    /// A click counts only if it is a hardware click on this control and the control is not covered.
    private func accepts(_ control: NSView?, _ name: String) -> Bool {
        guard isHardwareClick(on: control) else { onIgnored("\(name)_click_not_hardware"); return false }
        guard isUncovered(control) else { onIgnored("\(name)_click_occluded"); return false }
        return true
    }

    /// The foreground box is a control like the buttons: a toggle that is not accepted is undone and
    /// logged, so only the person can tick it.
    @objc private func foregroundToggled() {
        guard !finished, let box = foregroundBox else { return }
        if !accepts(box, "foreground") {
            box.state = (box.state == .on) ? .off : .on
        }
    }

    @objc private func allowClicked() {
        guard !finished else { return }
        guard accepts(allowButton, "allow") else { return }
        guard Date().timeIntervalSince(shownAt) >= ApprovalPanelController.allowDelay else {
            onIgnored("allow_click_too_early")
            return
        }
        finish(.allow(foreground: foregroundBox?.state == .on))
    }

    @objc private func denyClicked() {
        guard !finished else { return }
        guard accepts(denyButton, "deny") else { return }
        finish(.deny)
    }

    func windowWillClose(_ notification: Notification) {
        if !finished { finish(.deny) }
    }

    /// Closes the panel without a person's answer (timeout, stop key, sleep): reported as a denial.
    func dismiss() {
        if !finished { finish(.deny) }
    }

    private func finish(_ result: PanelResult) {
        finished = true
        panel?.delegate = nil
        panel?.orderOut(nil)
        panel?.close()
        panel = nil
        onResult(result)
    }
}
