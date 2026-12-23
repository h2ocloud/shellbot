import AppKit
import CoreImage
import QuartzCore

// "The AI is moving the mouse": purely visual effects, so the person can tell whose pointer it is.
//   - the AI's cursor: the helper glides the real pointer to each target (Live.swift warps it; no mouse-moved events), and
//     this file draws a soft blue silhouette of the real arrow behind it plus a small "AI" tag, a press and a ripple on each
//     click, fading about 1.5 s after the last action. The real system cursor stays on top: the helper cannot hide it.
//     The window starts a little down-right of the arrow's tip, so it never covers the tip and a lookup there never finds it;
//   - a rounded outline of the field that typing or a key goes to, fading in under a second;
//   - the screen frame: a thin, translucent glow along the edges of each screen while a live session exists.
// All are borderless, non-activating panels that ignore the mouse and never take focus, and all are the helper's own windows:
// the AI's screen pictures leave them out (Live.swift excludes this process), and the approval panel's cover check skips this
// process. Nothing here decides, starts, extends or approves anything, and nothing here runs while no effect is shown: there
// is no repeating timer, only Core Animation (which stops when the window is taken off screen) and one pending fade-out
// after an action. A performed step also pulses the frame once.

/// The rules, with no AppKit window in them, so the self-test can run them.
enum FxRules {
    /// Every effect window sits one level below the approval panel's (`.floating`), so the panel is always drawn on top of them.
    static let belowApprovalPanel = NSWindow.Level(rawValue: NSWindow.Level.floating.rawValue - 1)
    /// The AI's cursor stays this long after its last pointer action, then fades.
    static let cursorFade: TimeInterval = 1.5
    /// How wide the screen frame is, in points: a thin band at the edges, nothing across the middle of the screen.
    static let frameThickness: CGFloat = 18
    /// The glow is one ring with round corners, cut into the four bands: the corners' radius, and how far in the glow reaches.
    /// The two are chosen so that the ring's corner never leaves the bands (`frameFits`).
    static let frameCorner: CGFloat = 22
    static let frameGlow: CGFloat = 16
    static let frameLine: CGFloat = 2
    /// The cursor effect fades over this long once its `cursorFade` is over.
    static let cursorFadeSeconds: TimeInterval = 1.0
    /// The screen frame flashes brighter for this long on every performed step, then is back to normal.
    static let pulseSeconds: TimeInterval = 0.6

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

    /// The centre of an element's or window's frame the helper read (global Core Graphics points, as the accessibility API gives
    /// them: the same space as the pointer posts). nil when the frame is empty or not a number, or its centre is on no display
    /// (scrolled away): nothing is drawn for it then.
    static func glowCentre(of frame: CGRect, screens: [CGRect]) -> CGPoint? {
        guard frame.origin.x.isFinite, frame.origin.y.isFinite, frame.width.isFinite, frame.height.isFinite,
              frame.width >= 1, frame.height >= 1 else { return nil }
        let c = CGPoint(x: frame.midX, y: frame.midY)
        return screens.contains { $0.contains(c) } ? c : nil
    }

    // MARK: the glide: the real pointer travels to the target instead of jumping

    static let glideMinSeconds: TimeInterval = 0.20
    static let glideMaxSeconds: TimeInterval = 0.35
    /// From this distance on the glide takes `glideMaxSeconds`; shorter ones are scaled between the two.
    static let glideFarDistance: CGFloat = 1200
    /// Closer than this (points) the pointer is already there: nothing to glide.
    static let glideStillDistance: CGFloat = 3
    static let glideHz: Double = 60

    /// How long the glide over `distance` points takes: 0.20 s for a short one up to 0.35 s for a long one; 0 when the pointer
    /// is already there (or the distance is not a number).
    static func glideDuration(distance: CGFloat) -> TimeInterval {
        guard distance.isFinite, distance > glideStillDistance else { return 0 }
        let f = Double(min(1, distance / glideFarDistance))
        return glideMinSeconds + (glideMaxSeconds - glideMinSeconds) * f
    }

    /// The number of 60 Hz steps for `duration` seconds: at least 1 for any positive duration, 0 for none.
    static func glideSteps(duration: TimeInterval) -> Int {
        guard duration.isFinite, duration > 0 else { return 0 }
        return max(1, Int((duration * glideHz).rounded(.up)))
    }

    /// Ease-out (cubic): quick at first, settling on the target. 0 at 0, 1 at 1, never outside [0, 1].
    static func eased(_ t: Double) -> Double {
        guard t.isFinite else { return 1 }
        let c = min(1, max(0, t))
        return 1 - pow(1 - c, 3)
    }

    /// Where the pointer is at progress `t` (0...1 of the glide's time). Exactly `from` at 0 and exactly `to` at 1.
    static func glidePoint(from: CGPoint, to: CGPoint, t: Double) -> CGPoint {
        if !(t < 1) { return to }
        if !(t > 0) { return from }
        let e = CGFloat(eased(t))
        return CGPoint(x: from.x + (to.x - from.x) * e, y: from.y + (to.y - from.y) * e)
    }

    // MARK: the AI's cursor drawn behind the real one

    /// The overlay's top-left corner sits this far down-right of the arrow's tip (points), so the window never covers the tip:
    /// an accessibility lookup at the tip never finds the helper's own window.
    static let overlayOffset: CGFloat = 2
    static let overlaySize = CGSize(width: 72, height: 64)
    /// The silhouette behind the real arrow is this much bigger, grown around the tip.
    static let arrowScale: CGFloat = 1.4
    /// The "AI" tag: where its top-left corner is (right and below the tip, points) and its size.
    static let tagOffset = CGPoint(x: 13, y: 20)
    static let tagSize = CGSize(width: 24, height: 15)
    /// A press shrinks the silhouette to this for `pressSeconds` and back; the ripple lasts `rippleSeconds`.
    static let pressScale: CGFloat = 0.9
    static let pressSeconds: TimeInterval = 0.15
    static let rippleSeconds: TimeInterval = 0.48

    /// The overlay's window for an arrow tip at `p` (global Core Graphics points), in AppKit points: its top-left corner is
    /// `overlayOffset` down and right of `p`, so the window never contains the tip.
    static func overlayFrame(hotspot p: CGPoint, primaryHeight: CGFloat) -> NSRect {
        NSRect(x: p.x + overlayOffset, y: primaryHeight - p.y - overlayOffset - overlaySize.height,
               width: overlaySize.width, height: overlaySize.height)
    }

    /// The tip's place in the overlay's own view (origin bottom left): just outside its top-left corner.
    static var hotspotInOverlay: CGPoint { CGPoint(x: -overlayOffset, y: overlaySize.height + overlayOffset) }

    /// The tag's rectangle in the overlay's own view (origin bottom left).
    static var tagRect: CGRect {
        let h = hotspotInOverlay
        return CGRect(x: h.x + tagOffset.x, y: h.y - tagOffset.y - tagSize.height, width: tagSize.width, height: tagSize.height)
    }

    // MARK: the field outline for typing and keys

    static let outlineSeconds: TimeInterval = 0.8
    static let outlinePad: CGFloat = 3

    /// The outline's window around a field whose frame the helper read (global Core Graphics points), in AppKit points.
    /// nil when the frame is empty or not a number, or its centre is on no display.
    static func outlineFrame(of frame: CGRect, screens: [CGRect], primaryHeight: CGFloat) -> NSRect? {
        guard glowCentre(of: frame, screens: screens) != nil else { return nil }
        return NSRect(x: frame.minX - outlinePad, y: primaryHeight - frame.maxY - outlinePad,
                      width: frame.width + 2 * outlinePad, height: frame.height + 2 * outlinePad)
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

    /// How far a point is inside the ring's outer edge, from its distances to the nearest upright and level screen edge.
    /// Along a side that is the distance to the edge; in a corner it goes round the arc. Negative: outside the round corner.
    static func ringDepth(fromSide x: CGFloat, fromEnd y: CGFloat, corner r: CGFloat = frameCorner) -> CGFloat {
        guard x < r, y < r else { return min(x, y) }
        return r - hypot(r - x, r - y)
    }

    /// How strong the ring is at that depth, 0 to 1: a thin line at the edge, then a glow that runs out softly. `pixel` is one
    /// pixel in points: the round edge is smoothed over that much.
    static func ringStrength(depth d: CGFloat, bright: Bool, pixel: CGFloat = 0.5) -> CGFloat {
        let line: CGFloat = bright ? frameLine + 1 : frameLine
        let inside = min(1, max(0, d / pixel + 0.5))
        let left = max(0, 1 - max(0, d) / frameGlow)
        let glow = (bright ? 1 : 0.8) * pow(left, 2.2)
        let onLine = min(1, max(0, (line - d) / pixel + 0.5)) * (bright ? 1 : 0.85)
        return inside * max(glow, onLine)
    }

    /// The corner of the ring reaches furthest in on its diagonal; that point has to lie within the bands.
    static var frameFits: Bool { frameCorner - (frameCorner - frameGlow) / 2.0.squareRoot() <= frameThickness }

    /// The part of the screen the frame never touches: what is left when the bands are taken away.
    static func clearCentre(in bounds: CGRect, topInset: CGFloat = 0, thickness: CGFloat = frameThickness) -> CGRect {
        let b = bands(in: bounds, topInset: topInset, thickness: thickness)
        guard b.count == 4 else { return bounds }
        return CGRect(x: b[2].maxX, y: b[1].maxY, width: b[3].minX - b[2].maxX, height: b[0].minY - b[1].maxY)
    }
}

/// What the red banner says when a step is performed. Two lines with two speakers, never mixed, the helper's first and bolder:
///   - what the helper did, in fixed phrases plus the app's name, which the helper read itself: never any text the AI sent
///     (typed text, keys, reasons) and never an element's title (page or app content);
///   - what the AI says the step is for (`intent`), always under the helper's own label "AI says", so it cannot pass for a
///     message of ShellBot, and never while a window of the helper is open (HelperWindows): the AI must not be able to tell the
///     person what to press there. It decides nothing, is not written to the log, and what the step types is taken out of it.
enum StepNote {
    enum Kind: CaseIterable { case open, type, key, press, click, scroll, drag }

    /// How long the phrase stays before the banner says its normal text again.
    static let seconds: TimeInterval = 2
    /// With the AI's own words it stays until the next step, at most this long.
    static let intentSeconds: TimeInterval = 20
    static let maxName = 24
    static let maxIntent = 40
    static let maxRaw = 400
    static let maxMarks = 3

    /// Traditional Chinese when the first preferred language is Chinese, English otherwise.
    static func isChinese(_ languages: [String]) -> Bool { languages.first?.lowercased().hasPrefix("zh") == true }

    /// The app's name made safe for one line of the banner: no control, format (bidi, zero width) or line characters, at most
    /// `maxName` characters. nil when nothing is left.
    static func cleanName(_ raw: String?) -> String? {
        guard let raw = raw else { return nil }
        let kept = String(String.UnicodeScalarView(raw.unicodeScalars.filter {
            ![.control, .format, .lineSeparator, .paragraphSeparator, .unassigned, .privateUse, .surrogate].contains($0.properties.generalCategory)
        }))
        let name = String(kept.trimmingCharacters(in: .whitespaces).prefix(maxName)).trimmingCharacters(in: .whitespaces)
        return name.isEmpty ? nil : name
    }

    /// Text as plain characters on one line: no control, format (zero width, soft hyphen, bidi), private or line characters, and
    /// no more marks on one letter than a real script puts there (a pile of them would be drawn over the line above).
    static func plain(_ raw: String) -> String {
        var out = String.UnicodeScalarView(), marks = 0
        for s in raw.unicodeScalars.prefix(maxRaw) {
            // invisible ones first: the system counts U+200B as a space, and a space would cut a key in two
            if s.properties.generalCategory == .format || s.properties.isDefaultIgnorableCodePoint { continue }
            if CharacterSet.whitespacesAndNewlines.contains(s) { out.append(" "); marks = 0; continue }
            switch s.properties.generalCategory {
            case .control, .lineSeparator, .paragraphSeparator, .unassigned, .privateUse, .surrogate, .enclosingMark: continue
            case .nonspacingMark, .spacingMark:
                marks += 1
                if marks > maxMarks || out.isEmpty { continue }
            default: marks = 0
            }
            out.append(s)
        }
        return String(out).split(separator: " ").joined(separator: " ")
    }

    /// The AI's words for one line of the banner: plain characters only, at most `maxIntent`; `typed` (what the step types or
    /// sets) is replaced by dots. nil: nothing usable was given, or it looks like a key or a password. The text is made plain
    /// first and looked at after that, so an invisible character in the middle hides nothing from the two checks.
    static func intent(_ raw: String?, typed: String? = nil) -> String? {
        guard let raw = raw else { return nil }
        var line = plain(raw)
        guard !LiveRules.looksLikeSecret(line) else { return nil }
        let t = plain(typed ?? "")
        if t.count >= 3 { line = line.replacingOccurrences(of: t, with: "\u{2026}", options: .caseInsensitive) }
        guard line.contains(where: { $0.isLetter || $0.isNumber }) else { return nil }
        return line.count <= maxIntent ? line : String(line.prefix(maxIntent - 1)) + "\u{2026}"
    }

    /// The helper's label in front of the AI's words.
    static func speaker(zh: Bool) -> String { zh ? "AI 說" : "AI says" }

    /// The phrase for one step. `app` is the front app's name (for `open`: the app being opened); without one the
    /// "in <app>" part is left out.
    static func phrase(_ kind: Kind, app rawApp: String?, zh: Bool) -> String {
        let app = cleanName(rawApp)
        if zh {
            if kind == .open { return "AI：開啟 " + (app ?? "App") }
            let what: String
            switch kind {
            case .type: what = "輸入文字"
            case .key: what = "按下按鍵"
            case .press: what = "按下介面上的項目"
            case .click: what = "點一下"
            case .scroll: what = "捲動"
            default: what = "拖曳"
            }
            return "AI：" + (app.map { "在 \($0) " } ?? "") + what
        }
        if kind == .open { return "AI: opening " + (app ?? "an app") }
        let what: String
        switch kind {
        case .type: what = "typing"
        case .key: what = "pressing a key"
        case .press: what = "pressing an item"
        case .click: what = "clicking"
        case .scroll: what = "scrolling"
        default: what = "dragging"
        }
        return "AI: " + what + (app.map { " in \($0)" } ?? "")
    }

    /// The banner's normal text, the stop keys (always beside the helper's line) and its Stop button.
    static func normalText(zh: Bool) -> String {
        zh ? "ShellBot：AI 正在看這個畫面並操作" : "ShellBot: an AI is watching this screen and acting"
    }

    static func stopKeys(zh: Bool) -> String { zh ? "Control+Option+Esc 停止" : "Control+Option+Esc stops it" }

    /// The AI's line, after the helper's label.
    static func said(_ intent: String, zh: Bool) -> String { speaker(zh: zh) + (zh ? "\u{FF1A}" : ": ") + intent }

    static func stopLabel(zh: Bool) -> String { zh ? "停止" : "Stop" }
}

private final class FxPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
    /// The overlay sits at the pointer, also at a screen's edge: macOS must not push it back inside the screen.
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect { frameRect }
}

/// Owns the effect windows. Every entry point may be called from any thread; the work is done on the main thread.
final class FxOverlay {
    private let lock = NSLock()
    private var cursorOn = true
    private var screenOn = true
    private var activeOn = false
    // main thread only from here
    private var cursorPanel: FxPanel?
    private var cursorView: NSView?
    private var arrowLayer: CALayer?
    private var lastAction: TimeInterval?
    private var generation = 0
    private var fading = false
    private var fadeWork: DispatchWorkItem?
    private var outlinePanel: FxPanel?
    private var outlineGeneration = 0
    private var frames: [FxPanel] = []
    private var frameSides: [Int] = []
    private var screenObserver: NSObjectProtocol?

    private static func uptime() -> TimeInterval { ProcessInfo.processInfo.systemUptime }
    private static func primaryHeight() -> CGFloat { NSScreen.screens.first?.frame.height ?? 0 }
    private static func reducedMotion() -> Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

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

    /// The cursor effect's switch: when it is on the helper glides the pointer to each target.
    var cursorEnabled: Bool {
        lock.lock(); defer { lock.unlock() }
        return cursorOn
    }

    /// The system's reduce-motion setting (read on the main thread): no glide, no press, no ripple, no fades.
    func reducedMotion() -> Bool {
        if Thread.isMainThread { return FxOverlay.reducedMotion() }
        var r = false
        DispatchQueue.main.sync { r = FxOverlay.reducedMotion() }
        return r
    }

    /// An AI session is live (the banner's lifetime): the screen frame goes up, and comes down when it ends.
    func setActive(_ active: Bool) {
        lock.lock(); activeOn = active; lock.unlock()
        DispatchQueue.main.async { [self] in
            if !active { hideCursor() }
            refreshScreen()
        }
    }

    /// The helper moved the pointer to `p` (global Core Graphics points) or pressed a button there: the AI's cursor is drawn at
    /// `p`, and a press shows its feedback and ripple (the ripple is drawn here, after the step's final target check).
    func pointer(_ p: CGPoint, down: Bool) {
        guard cursorEnabled else { return }
        DispatchQueue.main.async { [self] in
            showCursor(at: p)
            if down { pressFeedback() }
        }
    }

    /// One step of the glide: the pointer is at `p` now. Returns when the overlay is there, so it is never behind the pointer.
    func follow(_ p: CGPoint) {
        guard cursorEnabled else { return }
        if Thread.isMainThread { showCursor(at: p) } else { DispatchQueue.main.sync { showCursor(at: p) } }
    }

    /// Typing or a key goes to the field with this frame (global Core Graphics points): a rounded outline around it, gone in
    /// under a second. Only with the cursor switch on.
    func outline(around frame: CGRect) {
        guard cursorEnabled else { return }
        DispatchQueue.main.async { [self] in showOutline(frame) }
    }

    /// A performed step: the screen frame flashes brighter for `FxRules.pulseSeconds`, then is back. Only while the frame is up
    /// (a live session with the screen switch on). With reduced motion it is the same brief change without a fade.
    func pulse() {
        DispatchQueue.main.async { [self] in flashFrames() }
    }

    /// Takes the field outline down at once and waits for it: the helper looks at what is under the pointer (an AX hit test) right
    /// before it acts, and a window over the field must not be what that finds. (The cursor overlay never covers the tip.)
    func hideOutlineNow() {
        if Thread.isMainThread { hideOutline() } else { DispatchQueue.main.sync { hideOutline() } }
    }

    // MARK: the AI's cursor

    /// The silhouette of the real arrow: blue and soft-edged, `FxRules.arrowScale` times its size, with the tip at `hotspot`
    /// (points from the image's top-left). Drawn once from the system's own arrow, so it follows the person's cursor theme.
    private struct Art { let image: CGImage; let size: CGSize; let hotspot: CGPoint }
    private static var art: Art?

    private static let blue = NSColor(calibratedRed: 115.0 / 255, green: 158.0 / 255, blue: 1.0, alpha: 1)

    private static func arrowArt(backing: CGFloat) -> Art? {
        if let a = art { return a }
        let cursor = NSCursor.arrow
        let source = cursor.image
        guard source.size.width > 0, source.size.height > 0 else { return nil }   // NSApplication not initialised
        var rect = CGRect(origin: .zero, size: source.size)
        guard let arrow = source.cgImage(forProposedRect: &rect, context: nil, hints: nil) else { return nil }
        let k = FxRules.arrowScale
        let pad: CGFloat = 14
        let w = source.size.width * k + 2 * pad, h = source.size.height * k + 2 * pad
        let pw = Int((w * backing).rounded(.up)), ph = Int((h * backing).rounded(.up))
        guard let ctx = CGContext(data: nil, width: pw, height: ph, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        ctx.scaleBy(x: backing, y: backing)
        // the arrow's own picture, grown; then tinted: blue wherever it has any colour
        ctx.draw(arrow, in: CGRect(x: pad, y: pad, width: source.size.width * k, height: source.size.height * k))
        ctx.setBlendMode(.sourceIn)
        ctx.setFillColor(blue.cgColor)
        ctx.fill(CGRect(x: 0, y: 0, width: w, height: h))
        guard let flat = ctx.makeImage() else { return nil }
        // only the arrow itself counts: the system picture's soft drop shadow (low alpha) is cut away before blurring
        guard let cut = CIFilter(name: "CIColorMatrix") else { return nil }
        cut.setValue(CIImage(cgImage: flat), forKey: kCIInputImageKey)
        cut.setValue(CIVector(x: 0, y: 0, z: 0, w: 3), forKey: "inputAVector")
        cut.setValue(CIVector(x: 0, y: 0, z: 0, w: -1.2), forKey: "inputBiasVector")
        guard let floor = CIFilter(name: "CIColorClamp") else { return nil }
        floor.setValue(cut.outputImage, forKey: kCIInputImageKey)      // no negative alpha where the picture is empty
        guard let ci = floor.outputImage?.cropped(to: CIImage(cgImage: flat).extent) else { return nil }
        // the blurred arrow, its alpha boosted by `gain` (clamped) and its colour set to the blue: the soft lit edge
        func lit(_ radius: CGFloat, gain: CGFloat) -> CIImage? {
            guard let f = CIFilter(name: "CIGaussianBlur") else { return nil }
            f.setValue(ci, forKey: kCIInputImageKey)
            f.setValue(radius * backing, forKey: kCIInputRadiusKey)
            guard let out = f.outputImage?.cropped(to: ci.extent), let m = CIFilter(name: "CIColorMatrix"),
                  let clamp = CIFilter(name: "CIColorClamp") else { return nil }
            let zero = CIVector(x: 0, y: 0, z: 0, w: 0)
            m.setValue(out, forKey: kCIInputImageKey)
            m.setValue(zero, forKey: "inputRVector"); m.setValue(zero, forKey: "inputGVector"); m.setValue(zero, forKey: "inputBVector")
            m.setValue(CIVector(x: 0, y: 0, z: 0, w: gain), forKey: "inputAVector")
            m.setValue(CIVector(x: blue.redComponent, y: blue.greenComponent, z: blue.blueComponent, w: 0), forKey: "inputBiasVector")
            clamp.setValue(m.outputImage, forKey: kCIInputImageKey)
            return clamp.outputImage
        }
        // a wide soft glow under a tighter one, both boosted so they spread a little beyond the arrow: reads as the real arrow
        // lit up, with no hard edge of its own
        guard let wide = lit(6, gain: 2.6), let tight = lit(1.6, gain: 1.6),
              let done = CIContext().createCGImage(tight.composited(over: wide), from: ci.extent) else { return nil }
        let a = Art(image: done, size: CGSize(width: w, height: h),
                    hotspot: CGPoint(x: pad + cursor.hotSpot.x * k, y: pad + cursor.hotSpot.y * k))
        art = a
        return a
    }

    private func makeCursorPanel() -> FxPanel {
        let size = FxRules.overlaySize
        let panel = FxPanel(contentRect: NSRect(origin: .zero, size: size),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        FxOverlay.configureWindow(panel, level: FxRules.belowApprovalPanel)
        let view = NSView(frame: NSRect(origin: .zero, size: size))
        view.wantsLayer = true
        let backing = NSScreen.main?.backingScaleFactor ?? 2
        let tip = FxRules.hotspotInOverlay
        // The arrow's silhouette, its tip exactly where the real tip is (outside the window's corner), so growing or shrinking
        // it about its anchor never moves the tip.
        let silhouette = CALayer()
        if let art = FxOverlay.arrowArt(backing: backing) {
            silhouette.contents = art.image
            silhouette.contentsScale = backing
            silhouette.bounds = CGRect(origin: .zero, size: art.size)
            silhouette.anchorPoint = CGPoint(x: art.hotspot.x / art.size.width, y: 1 - art.hotspot.y / art.size.height)
            silhouette.position = tip
        } else {
            // no system arrow to copy (should not happen): a plain soft blue dot at the tip's side
            silhouette.backgroundColor = FxOverlay.blue.withAlphaComponent(0.55).cgColor
            silhouette.bounds = CGRect(x: 0, y: 0, width: 18, height: 18)
            silhouette.cornerRadius = 9
            silhouette.position = CGPoint(x: tip.x + 10, y: tip.y - 10)
        }
        // the window's top and left edges (the sides facing the tip) fade out over a few points instead of ending hard
        let art = CALayer()
        art.frame = view.bounds
        art.addSublayer(silhouette)
        art.mask = FxOverlay.feather(view.bounds, horizontal: false)
        view.layer?.addSublayer(art)
        view.layer?.addSublayer(FxOverlay.tagLayer(backing: backing))
        view.layer?.mask = FxOverlay.feather(view.bounds, horizontal: true)
        panel.contentView = view
        cursorView = view
        arrowLayer = silhouette
        return panel
    }

    /// A mask that is clear at the left edge (`horizontal`) or the top edge and fully opaque a few points in.
    private static func feather(_ bounds: CGRect, horizontal: Bool) -> CALayer {
        let g = CAGradientLayer()
        g.frame = bounds
        let clear = NSColor.clear.cgColor, solid = NSColor.black.cgColor
        let edge: CGFloat = 5
        if horizontal {
            g.colors = [clear, solid, solid]
            g.locations = [0, NSNumber(value: Double(edge / bounds.width)), 1]
            g.startPoint = CGPoint(x: 0, y: 0.5); g.endPoint = CGPoint(x: 1, y: 0.5)
        } else {
            g.colors = [solid, solid, clear]
            g.locations = [0, NSNumber(value: Double(1 - edge / bounds.height)), 1]
            g.startPoint = CGPoint(x: 0.5, y: 0); g.endPoint = CGPoint(x: 0.5, y: 1)
        }
        return g
    }

    /// The small rounded "AI" tag, below and right of the tip: a fixed word, never text from the AI or the screen.
    private static func tagLayer(backing: CGFloat) -> CALayer {
        let tag = CALayer()
        tag.frame = FxRules.tagRect
        tag.backgroundColor = blue.cgColor
        tag.cornerRadius = FxRules.tagSize.height / 2
        tag.borderColor = NSColor.white.cgColor
        tag.borderWidth = 1.5
        tag.shadowColor = blue.cgColor
        tag.shadowOpacity = 0.8
        tag.shadowRadius = 4
        tag.shadowOffset = .zero
        let text = CATextLayer()
        text.string = "AI"
        text.font = NSFont.boldSystemFont(ofSize: 10)
        text.fontSize = 10
        text.foregroundColor = NSColor.white.cgColor
        text.alignmentMode = .center
        text.contentsScale = backing
        text.frame = CGRect(x: 0, y: (FxRules.tagSize.height - 12) / 2 - 0.5, width: FxRules.tagSize.width, height: 12)
        tag.addSublayer(text)
        return tag
    }

    /// The AI's cursor is at `p`: the window is moved there at once (no animation: it must never lag behind the pointer), shown
    /// if it was hidden, and the fade-out is pushed back.
    private func showCursor(at p: CGPoint) {
        let panel = cursorPanel ?? makeCursorPanel()
        cursorPanel = panel
        generation += 1
        lastAction = FxOverlay.uptime()
        if fading {
            // a fade still running is stopped, and the cursor is fully there again
            fading = false
            NSAnimationContext.runAnimationGroup { ctx in
                ctx.duration = 0
                panel.animator().alphaValue = 1
            }
        }
        panel.setFrame(FxRules.overlayFrame(hotspot: p, primaryHeight: FxOverlay.primaryHeight()), display: false)
        if !panel.isVisible { panel.orderFrontRegardless() }
        scheduleFade()
    }

    /// A press: the silhouette shrinks a little and comes back, and a small ripple spreads from the tip. Not with reduced motion.
    /// Only the ring's part inside the window is seen: the window never covers the tip itself.
    private func pressFeedback() {
        guard !FxOverlay.reducedMotion(), let silhouette = arrowLayer, let layer = cursorView?.layer else { return }
        let press = CAKeyframeAnimation(keyPath: "transform.scale")
        press.values = [1.0, FxRules.pressScale, 1.0]
        press.keyTimes = [0, 0.4, 1]
        press.duration = FxRules.pressSeconds
        press.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        silhouette.add(press, forKey: "press")
        let d: CGFloat = 12
        let ring = CAShapeLayer()
        ring.bounds = CGRect(x: 0, y: 0, width: d, height: d)
        ring.position = FxRules.hotspotInOverlay
        ring.path = CGPath(ellipseIn: ring.bounds, transform: nil)
        ring.fillColor = nil
        ring.strokeColor = NSColor(calibratedRed: 0.8, green: 0.88, blue: 1.0, alpha: 0.95).cgColor
        ring.lineWidth = 1.5
        ring.opacity = 0
        let grow = CABasicAnimation(keyPath: "transform.scale")
        grow.fromValue = 0.5
        grow.toValue = 2.8
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = 0.95
        fade.toValue = 0
        let group = CAAnimationGroup()
        group.animations = [grow, fade]
        group.duration = FxRules.rippleSeconds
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
        let on = cursorEnabled
        let work = DispatchWorkItem { [weak self] in self?.fadeStep() }
        fadeWork = work
        let wait = max(0.05, FxRules.cursorRemaining(enabled: on, secondsSinceAction: lastAction.map { FxOverlay.uptime() - $0 }))
        DispatchQueue.main.asyncAfter(deadline: .now() + wait, execute: work)
    }

    private func fadeStep() {
        let on = cursorEnabled
        let left = FxRules.cursorRemaining(enabled: on, secondsSinceAction: lastAction.map { FxOverlay.uptime() - $0 })
        if on && left > 0.02 { scheduleFade(); return }
        guard let panel = cursorPanel, panel.isVisible else { return }
        let gen = generation
        fading = true
        let seconds = FxOverlay.reducedMotion() ? 0 : FxRules.cursorFadeSeconds
        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = seconds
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
        fading = false
        arrowLayer?.removeAllAnimations()
        cursorView?.layer?.sublayers?.filter { $0 is CAShapeLayer }.forEach { $0.removeFromSuperlayer() }
        cursorPanel?.alphaValue = 1
        cursorPanel?.orderOut(nil)
        hideOutline()
    }

    // MARK: the field outline

    private func showOutline(_ frame: CGRect) {
        let screens = FxOverlay.displayFrames()
        guard let rect = FxRules.outlineFrame(of: frame, screens: screens, primaryHeight: FxOverlay.primaryHeight()) else { return }
        let panel = outlinePanel ?? FxPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        if outlinePanel == nil { FxOverlay.configureWindow(panel, level: FxRules.belowApprovalPanel) }
        outlinePanel = panel
        outlineGeneration += 1
        let gen = outlineGeneration
        let view = NSView(frame: NSRect(origin: .zero, size: rect.size))
        view.wantsLayer = true
        let box = CALayer()
        box.frame = view.bounds.insetBy(dx: 1.5, dy: 1.5)
        box.cornerRadius = 7
        box.borderWidth = 2
        box.borderColor = FxOverlay.blue.cgColor
        box.shadowColor = FxOverlay.blue.cgColor
        box.shadowOpacity = 0.9
        box.shadowRadius = 4
        box.shadowOffset = .zero
        view.layer?.addSublayer(box)
        if !FxOverlay.reducedMotion() {
            let out = CABasicAnimation(keyPath: "opacity")
            out.fromValue = 1.0
            out.toValue = 0.0
            out.duration = FxRules.outlineSeconds
            out.timingFunction = CAMediaTimingFunction(name: .easeIn)
            out.fillMode = .forwards
            out.isRemovedOnCompletion = false
            box.add(out, forKey: "fade")
        }
        panel.contentView = view
        panel.setFrame(rect, display: false)
        panel.orderFrontRegardless()
        DispatchQueue.main.asyncAfter(deadline: .now() + FxRules.outlineSeconds) { [weak self] in
            if self?.outlineGeneration == gen { self?.hideOutline() }
        }
    }

    private func hideOutline() {
        outlineGeneration += 1
        outlinePanel?.orderOut(nil)
    }

    /// Every display's frame in global Core Graphics points (the same space as the accessibility API and the pointer posts).
    private static func displayFrames() -> [CGRect] {
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0 else { return [] }
        var ids: [CGDirectDisplayID] = Array(0..<count)
        guard CGGetActiveDisplayList(count, &ids, &count) == .success else { return [] }
        return ids.prefix(Int(count)).map { CGDisplayBounds($0) }
    }

    // MARK: the screen frame

    private func refreshScreen() {
        lock.lock(); let show = FxRules.screenShown(active: activeOn, enabled: screenOn); lock.unlock()
        frames.forEach { $0.orderOut(nil); $0.contentView?.layer?.removeAllAnimations() }
        frames = []
        frameSides = []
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
        let began = CACurrentMediaTime()             // one clock for all bands, so the ring breathes as one
        for screen in NSScreen.screens {
            let topInset = max(0, screen.frame.maxY - screen.visibleFrame.maxY)
            // One small panel per band: no helper window ever covers the middle of a screen.
            for (i, band) in FxRules.bands(in: CGRect(origin: .zero, size: screen.frame.size), topInset: topInset).enumerated() where band.width > 0 && band.height > 0 {
                let rect = band.offsetBy(dx: screen.frame.minX, dy: screen.frame.minY)
                let panel = FxPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
                FxOverlay.configureWindow(panel, level: FxRules.belowApprovalPanel)
                panel.contentView = FxOverlay.bandView(size: band.size, side: i, animates: animates, began: began, scale: screen.backingScaleFactor)
                panel.setFrame(rect, display: false)
                panel.orderFrontRegardless()
                frames.append(panel)
                frameSides.append(i)
            }
        }
    }

    private func flashFrames() {
        guard !frames.isEmpty else { return }
        let animates = FxRules.animates(reduceMotion: NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        for (panel, side) in zip(frames, frameSides) {
            guard let layer = panel.contentView?.layer else { continue }
            let flash = FxOverlay.bandLayer(bounds: layer.bounds, side: side, bright: true, scale: panel.backingScaleFactor)
            layer.addSublayer(flash)
            if animates {
                flash.opacity = 0
                let rise = CAKeyframeAnimation(keyPath: "opacity")
                rise.values = [0.0, 1.0, 0.0]
                rise.keyTimes = [0, 0.25, 1]
                rise.duration = FxRules.pulseSeconds
                rise.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
                flash.add(rise, forKey: "pulse")
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + FxRules.pulseSeconds) { flash.removeFromSuperlayer() }
        }
    }

    /// One band of the ring. `side`: 0 top, 1 bottom, 2 left, 3 right. `bright`: the step pulse's lighter, stronger colour,
    /// drawn over the normal band for a moment. Every band is a cut of the same ring (FxRules.ringDepth), so the glow goes
    /// round the corners without a seam. The picture holds the two ends; the straight part between them is stretched.
    static func bandLayer(bounds: CGRect, side: Int, bright: Bool, scale: CGFloat) -> CALayer {
        let layer = CALayer()
        layer.frame = bounds
        let level = side < 2
        let length = level ? bounds.width : bounds.height, depth = level ? bounds.height : bounds.width
        // The left and right bands start where the top and bottom ones end, so their ends are that much further along the arc.
        let offset = level ? 0 : depth
        let cap = min(max(0, FxRules.frameCorner - offset) + 2, length / 2)
        let px = max(1, scale)
        let capPx = max(1, Int((cap * px).rounded(.up))), depthPx = max(1, Int((depth * px).rounded()))
        let longPx = capPx * 2 + 2
        let w = level ? longPx : depthPx, h = level ? depthPx : longPx
        let c: (CGFloat, CGFloat, CGFloat) = bright ? (0.8, 0.9, 1.0) : (0.45, 0.62, 1.0)
        var bytes = Data(count: w * h * 4)
        for row in 0..<h {                                      // row 0 is the picture's top
            for col in 0..<w {
                let along = level ? col : row, across = level ? row : col
                let end = (CGFloat(min(along, longPx - 1 - along)) + 0.5) / px + offset
                let edge = CGFloat(side == 1 || side == 3 ? depthPx - 1 - across : across)
                let d = FxRules.ringDepth(fromSide: (edge + 0.5) / px, fromEnd: end)
                let a = FxRules.ringStrength(depth: d, bright: bright, pixel: 1 / px)
                let at = (row * w + col) * 4
                bytes[at] = UInt8((c.0 * a * 255).rounded()); bytes[at + 1] = UInt8((c.1 * a * 255).rounded())
                bytes[at + 2] = UInt8((c.2 * a * 255).rounded()); bytes[at + 3] = UInt8((a * 255).rounded())
            }
        }
        guard let data = CGDataProvider(data: bytes as CFData),
              let picture = CGImage(width: w, height: h, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: w * 4,
                                    space: CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB(),
                                    bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedLast.rawValue),
                                    provider: data, decode: nil, shouldInterpolate: false, intent: .defaultIntent) else { return layer }
        layer.contents = picture
        layer.contentsScale = px
        layer.contentsGravity = .resize
        let from = CGFloat(capPx) / CGFloat(longPx), size = 2 / CGFloat(longPx)
        layer.contentsCenter = level ? CGRect(x: from, y: 0, width: size, height: 1) : CGRect(x: 0, y: from, width: 1, height: size)
        return layer
    }

    /// One band of the frame, with its slow breathing unless motion is reduced.
    static func bandView(size: CGSize, side: Int, animates: Bool, began: CFTimeInterval, scale: CGFloat) -> NSView {
        let bounds = CGRect(origin: .zero, size: size)
        let view = NSView(frame: bounds)
        view.wantsLayer = true
        let root = bandLayer(bounds: bounds, side: side, bright: false, scale: scale)
        if animates {
            let breathe = CABasicAnimation(keyPath: "opacity")
            breathe.fromValue = 1.0
            breathe.toValue = 0.65
            breathe.duration = 2.4
            breathe.autoreverses = true
            breathe.repeatCount = .infinity
            breathe.beginTime = began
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
