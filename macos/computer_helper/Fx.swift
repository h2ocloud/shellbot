import AppKit
import QuartzCore

// "The AI is moving the mouse": two purely visual effects, so the person can tell whose pointer it is.
//   - the cursor glow: a soft halo that follows the pointer through the helper's moves and clicks (a ripple on each press),
//     and fades about 1.5 s after the last one;
//   - the screen frame: a thin, translucent glow along the edges of each screen while a live session exists.
// Both are borderless, non-activating panels that ignore the mouse and never take focus, and both are the helper's own
// windows: the AI's screen pictures leave them out (Live.swift excludes this process), and the approval panel's cover
// check skips this process. Nothing here decides, starts, extends or approves anything, and nothing here runs while no
// effect is shown: there is no repeating timer, only Core Animation (which stops when the window is taken off screen)
// and one pending fade-out after an action.

/// The rules, with no AppKit window in them, so the self-test can run them.
enum FxRules {
    /// Every effect window sits one level below the approval panel's (`.floating`), so the panel is always drawn on top of them.
    static let belowApprovalPanel = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue - 1)
    /// The glow stays this long after the AI's last pointer action, then fades.
    static let cursorFade: TimeInterval = 1.5
    /// How wide the screen frame is, in points: a thin band at the edges, nothing across the middle of the screen.
    static let frameThickness: CGFloat = 18
    /// The cursor glow's window (it holds the ripple too) and the halo inside it, in points.
    static let glowWindow: CGFloat = 220
    static let glowHalo: CGFloat = 140

    /// The flags a request carries: `fx` = {"cursor": bool, "screen": bool}. A flag that is missing, or not a boolean, is on.
    /// Only the exact value `false` turns one off.
    static func flags(from raw: [String: Any]) -> (cursor: Bool, screen: Bool) {
        ((raw["cursor"] as? Bool) != false, (raw["screen"] as? Bool) != false)
    }

    /// The screen frame is up while an AI session is live and its switch is on.
    static func screenShown(active: Bool, enabled: Bool) -> Bool { active && enabled }

    /// Seconds of glow left after the last pointer action; 0 when it is over or the switch is off or nothing happened yet.
    static func cursorRemaining(enabled: Bool, secondsSinceAction: TimeInterval?) -> TimeInterval {
        guard enabled, let s = secondsSinceAction, s >= 0 else { return 0 }
        return max(0, cursorFade - s)
    }

    /// No pulsing and no breathing when the person asked the system for reduced motion: a static glow.
    static func animates(reduceMotion: Bool) -> Bool { !reduceMotion }

    /// The glow's window, centred on a pointer position given in global Core Graphics points (origin top left of the
    /// primary screen); the result is in AppKit points (origin bottom left).
    static func glowFrame(at p: CGPoint, primaryHeight: CGFloat) -> NSRect {
        NSRect(x: p.x - glowWindow / 2, y: primaryHeight - p.y - glowWindow / 2, width: glowWindow, height: glowWindow)
    }

    /// The four bands of the screen frame inside `bounds` (AppKit points, origin bottom left): top, bottom, left, right.
    /// `topInset` keeps the top band under the menu bar. The left and right bands sit between the top and the bottom one, so the
    /// bands never overlap; together they cover a thin ring and nothing else.
    static func bands(in bounds: CGRect, topInset: CGFloat = 0, thickness: CGFloat = frameThickness) -> [CGRect] {
        let t = min(thickness, bounds.width / 4, bounds.height / 4)
        let inset = max(0, min(topInset, bounds.height / 4))
        let topY = bounds.maxY - inset - t
        let sideH = max(0, topY - (bounds.minY + t))
        return [
            CGRect(x: bounds.minX, y: topY, width: bounds.width, height: t),
            CGRect(x: bounds.minX, y: bounds.minY, width: bounds.width, height: t),
            CGRect(x: bounds.minX, y: bounds.minY + t, width: t, height: sideH),
            CGRect(x: bounds.maxX - t, y: bounds.minY + t, width: t, height: sideH),
        ]
    }

    /// The part of the screen the frame never touches: what is left when the bands are taken away.
    static func clearCentre(in bounds: CGRect, topInset: CGFloat = 0, thickness: CGFloat = frameThickness) -> CGRect {
        let b = bands(in: bounds, topInset: topInset, thickness: thickness)
        guard b.count == 4 else { return bounds }
        return CGRect(x: b[2].maxX, y: b[1].maxY, width: b[3].minX - b[2].maxX, height: b[0].minY - b[1].maxY)
    }
}

private final class FxPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

/// Owns the effect windows. Every entry point may be called from any thread; the work is done on the main thread.
final class FxOverlay {
    private let lock = NSLock()
    private var cursorOn = true
    private var screenOn = true
    private var activeOn = false
    // main thread only from here
    private var glow: FxPanel?
    private var glowView: NSView?
    private var haloLayer: CALayer?
    private var lastAction: TimeInterval?
    private var generation = 0
    private var fadeWork: DispatchWorkItem?
    private var frames: [FxPanel] = []
    private var screenObserver: NSObjectProtocol?

    private static func uptime() -> TimeInterval { ProcessInfo.processInfo.systemUptime }

    // MARK: entry points

    /// The two switches (settings.computer_use.fx_cursor / fx_screen), as the request carries them. Only a change does any work.
    func configure(cursor: Bool, screen: Bool) {
        lock.lock()
        let changed = cursor != cursorOn || screen != screenOn
        cursorOn = cursor
        screenOn = screen
        lock.unlock()
        guard changed else { return }
        DispatchQueue.main.async { [self] in
            if !cursor { hideCursor() }
            refreshScreen()
        }
    }

    /// An AI session is live (the banner's lifetime): the screen frame goes up, and comes down when it ends.
    func setActive(_ active: Bool) {
        lock.lock(); activeOn = active; lock.unlock()
        DispatchQueue.main.async { [self] in
            if !active { hideCursor() }
            refreshScreen()
        }
    }

    /// The helper moved the pointer to `p` (global Core Graphics points) or pressed a button there.
    func pointer(_ p: CGPoint, down: Bool) {
        lock.lock(); let on = cursorOn; lock.unlock()
        guard on else { return }
        DispatchQueue.main.async { [self] in showCursor(at: p, down: down) }
    }

    /// Takes the glow down at once and waits for it: the helper looks at what is under the pointer (an AX hit test) right before
    /// it acts, and its own window must not be what that finds.
    func hideCursorNow() {
        if Thread.isMainThread { hideCursor() } else { DispatchQueue.main.sync { hideCursor() } }
    }

    // MARK: the cursor glow

    private func makeGlow() -> FxPanel {
        let size = FxRules.glowWindow
        let panel = FxPanel(contentRect: NSRect(x: 0, y: 0, width: size, height: size),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        FxOverlay.configureWindow(panel, level: FxRules.belowApprovalPanel)
        let view = NSView(frame: NSRect(x: 0, y: 0, width: size, height: size))
        view.wantsLayer = true
        let halo = CAGradientLayer()
        halo.type = .radial
        let core = NSColor(calibratedRed: 0.45, green: 0.62, blue: 1.0, alpha: 1)
        let rim = NSColor(calibratedRed: 0.62, green: 0.45, blue: 1.0, alpha: 1)
        // A bright ring around the pointer, light in the middle: what the AI is about to click stays visible under it.
        halo.colors = [core.withAlphaComponent(0.28).cgColor, rim.withAlphaComponent(0.85).cgColor, rim.withAlphaComponent(0).cgColor]
        halo.locations = [0, 0.55, 1]
        halo.startPoint = CGPoint(x: 0.5, y: 0.5)
        halo.endPoint = CGPoint(x: 1, y: 1)
        let h = FxRules.glowHalo
        halo.bounds = CGRect(x: 0, y: 0, width: h, height: h)
        halo.position = CGPoint(x: size / 2, y: size / 2)
        view.layer?.addSublayer(halo)
        panel.contentView = view
        glowView = view
        haloLayer = halo
        return panel
    }

    private func showCursor(at p: CGPoint, down: Bool) {
        let primary = NSScreen.screens.first?.frame.height ?? 0
        let target = FxRules.glowFrame(at: p, primaryHeight: primary)
        let panel = glow ?? makeGlow()
        glow = panel
        let animates = FxRules.animates(reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        generation += 1
        lastAction = FxOverlay.uptime()
        let wasVisible = panel.isVisible && panel.alphaValue > 0.01
        // a fade still running is stopped, and the glow is fully there again
        NSAnimationContext.runAnimationGroup { ctx in
            ctx.duration = 0
            panel.animator().alphaValue = 1
        }
        if wasVisible && animates {
            // follows the pointer through the AI's moves
            NSAnimationContext.runAnimationGroup { ctx in
                ctx.duration = 0.09
                panel.animator().setFrame(target, display: true)
            }
        } else {
            panel.setFrame(target, display: true)
        }
        if !panel.isVisible { panel.orderFrontRegardless() }
        if animates { startPulse() } else { haloLayer?.removeAllAnimations() }
        if down && animates { ripple() }
        scheduleFade()
    }

    private func startPulse() {
        guard let halo = haloLayer, halo.animation(forKey: "pulse") == nil else { return }
        let scale = CABasicAnimation(keyPath: "transform.scale")
        scale.fromValue = 1.0
        scale.toValue = 1.22
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 1.0
        fade.toValue = 0.72
        let group = CAAnimationGroup()
        group.animations = [scale, fade]
        group.duration = 0.85
        group.autoreverses = true
        group.repeatCount = .infinity
        group.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        halo.add(group, forKey: "pulse")
    }

    /// A small ring that spreads from the pointer and fades: one per press.
    private func ripple() {
        guard let layer = glowView?.layer else { return }
        let d: CGFloat = 26
        let ring = CAShapeLayer()
        ring.bounds = CGRect(x: 0, y: 0, width: d, height: d)
        ring.position = CGPoint(x: FxRules.glowWindow / 2, y: FxRules.glowWindow / 2)
        ring.path = CGPath(ellipseIn: ring.bounds, transform: nil)
        ring.fillColor = nil
        ring.strokeColor = NSColor(calibratedRed: 0.7, green: 0.8, blue: 1.0, alpha: 0.95).cgColor
        ring.lineWidth = 2
        ring.opacity = 0
        let grow = CABasicAnimation(keyPath: "transform.scale")
        grow.fromValue = 0.5
        grow.toValue = 2.6
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 0.95
        fade.toValue = 0
        let group = CAAnimationGroup()
        group.animations = [grow, fade]
        group.duration = 0.55
        group.timingFunction = CAMediaTimingFunction(name: .easeOut)
        CATransaction.begin()
        CATransaction.setCompletionBlock { ring.removeFromSuperlayer() }
        layer.addSublayer(ring)
        ring.add(group, forKey: "ripple")
        CATransaction.commit()
    }

    /// One pending fade-out, replaced by every action. When it fires early (a later action moved the deadline) it waits again.
    private func scheduleFade() {
        fadeWork?.cancel()
        lock.lock(); let on = cursorOn; lock.unlock()
        let work = DispatchWorkItem { [weak self] in self?.fadeStep() }
        fadeWork = work
        let wait = max(0.05, FxRules.cursorRemaining(enabled: on, secondsSinceAction: lastAction.map { FxOverlay.uptime() - $0 }))
        DispatchQueue.main.asyncAfter(deadline: .now() + wait, execute: work)
    }

    private func fadeStep() {
        lock.lock(); let on = cursorOn; lock.unlock()
        let left = FxRules.cursorRemaining(enabled: on, secondsSinceAction: lastAction.map { FxOverlay.uptime() - $0 })
        if on && left > 0.02 { scheduleFade(); return }
        guard let panel = glow, panel.isVisible else { return }
        let gen = generation
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = 0.3
            panel.animator().alphaValue = 0
        }, completionHandler: { [weak self] in
            if self?.generation == gen { self?.hideCursor() }
        })
    }

    private func hideCursor() {
        fadeWork?.cancel()
        fadeWork = nil
        generation += 1
        lastAction = nil
        haloLayer?.removeAllAnimations()
        glowView?.layer?.sublayers?.filter { $0 !== haloLayer }.forEach { $0.removeFromSuperlayer() }
        glow?.orderOut(nil)
    }

    // MARK: the screen frame

    private func refreshScreen() {
        lock.lock(); let show = FxRules.screenShown(active: activeOn, enabled: screenOn); lock.unlock()
        frames.forEach { $0.orderOut(nil); $0.contentView?.layer?.removeAllAnimations() }
        frames = []
        if !show {
            if let o = screenObserver { NotificationCenter.default.removeObserver(o); screenObserver = nil }
            return
        }
        if screenObserver == nil {
            screenObserver = NotificationCenter.default.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
                self?.refreshScreen()
            }
        }
        let animates = FxRules.animates(reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        for screen in NSScreen.screens {
            let topInset = max(0, screen.frame.maxY - screen.visibleFrame.maxY)
            // One small panel per band: no helper window ever covers the middle of a screen.
            for (i, band) in FxRules.bands(in: CGRect(origin: .zero, size: screen.frame.size), topInset: topInset).enumerated() where band.width > 0 && band.height > 0 {
                let rect = band.offsetBy(dx: screen.frame.minX, dy: screen.frame.minY)
                let panel = FxPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
                FxOverlay.configureWindow(panel, level: FxRules.belowApprovalPanel)
                panel.contentView = FxOverlay.bandView(size: band.size, side: i, animates: animates)
                panel.setFrame(rect, display: false)
                panel.orderFrontRegardless()
                frames.append(panel)
            }
        }
    }

    /// One band of the frame: strong at the screen's edge, nothing at its inner side. `side`: 0 top, 1 bottom, 2 left, 3 right.
    private static func bandView(size: CGSize, side: Int, animates: Bool) -> NSView {
        let bounds = CGRect(origin: .zero, size: size)
        let view = NSView(frame: bounds)
        view.wantsLayer = true
        let root = CALayer()
        root.frame = bounds
        let edge = NSColor(calibratedRed: 0.45, green: 0.62, blue: 1.0, alpha: 1)
        let g = CAGradientLayer()
        g.frame = bounds
        g.colors = [edge.withAlphaComponent(0.8).cgColor, edge.withAlphaComponent(0.3).cgColor, edge.withAlphaComponent(0).cgColor]
        g.locations = [0, 0.4, 1]
        let w: CGFloat = 2
        let line = CALayer()
        line.backgroundColor = edge.withAlphaComponent(0.85).cgColor
        switch side {
        case 0:
            g.startPoint = CGPoint(x: 0.5, y: 1); g.endPoint = CGPoint(x: 0.5, y: 0)
            line.frame = CGRect(x: 0, y: bounds.height - w, width: bounds.width, height: w)
        case 1:
            g.startPoint = CGPoint(x: 0.5, y: 0); g.endPoint = CGPoint(x: 0.5, y: 1)
            line.frame = CGRect(x: 0, y: 0, width: bounds.width, height: w)
        case 2:
            g.startPoint = CGPoint(x: 0, y: 0.5); g.endPoint = CGPoint(x: 1, y: 0.5)
            line.frame = CGRect(x: 0, y: 0, width: w, height: bounds.height)
        default:
            g.startPoint = CGPoint(x: 1, y: 0.5); g.endPoint = CGPoint(x: 0, y: 0.5)
            line.frame = CGRect(x: bounds.width - w, y: 0, width: w, height: bounds.height)
        }
        root.addSublayer(g)
        root.addSublayer(line)
        if animates {
            let breathe = CABasicAnimation(keyPath: "opacity")
            breathe.fromValue = 1.0
            breathe.toValue = 0.65
            breathe.duration = 2.4
            breathe.autoreverses = true
            breathe.repeatCount = .infinity
            breathe.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
            root.add(breathe, forKey: "breathe")
        }
        view.layer?.addSublayer(root)
        return view
    }

    private static func configureWindow(_ p: NSPanel, level: NSWindow.Level) {
        p.isOpaque = false
        p.backgroundColor = .clear
        p.hasShadow = false
        p.level = level
        p.ignoresMouseEvents = true
        p.hidesOnDeactivate = false
        p.isReleasedWhenClosed = false
        p.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
    }
}
