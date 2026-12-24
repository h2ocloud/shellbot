import AppKit

// The hand-over part of the session window and the summary window at a grant's end (Grant.swift has the rules).

struct GrantStrings: Equatable {
    let box: String
    let hours: String
    let kindsLabel: String
    let send: String
    let delete: String
    let publish: String
    let includes: String
    let listSeparator: String
    let sitesBox: String
    let noSites: String
    let ignoredSites: String
    let note: String
    let summaryTitle: String
    let summaryTime: String
    let summarySteps: String
    let summaryApps: String
    let summaryKind: String
    let summaryNone: String
    let close: String
    let reasons: [String: String]
    let backgroundBox: String
    let backgroundNote: String
    let backgroundNoPicture: String
    let backgroundWindow: String
    let backgroundSite: String
    let backgroundSiteUnread: String
    let badge: String
    let badgeTabs: String
    let badgeStop: String
    let shortKinds: [String]
    let listJoin: String

    /// The badge's two lines: the minutes left of the longest running grant; the kinds every running grant together
    /// covers and the tabs.
    func badgeText(kinds: Set<GrantKind>, minutesLeft: Int, tabs: Int) -> String {
        let names = kinds.sorted().map { shortKinds[GrantKind.allCases.firstIndex(of: $0) ?? 0] }.joined(separator: listJoin)
        return String(format: badge, minutesLeft) + "\n" + (names.isEmpty ? "—" : names) + (tabs > 1 ? String(format: badgeTabs, tabs) : "")
    }

    func name(_ k: GrantKind) -> String {
        switch k {
        case .send: return send
        case .delete: return delete
        case .publish: return publish
        }
    }

    /// The warning line under the kinds: the ones ticked, by name.
    func includesLine(_ kinds: Set<GrantKind>) -> String? {
        kinds.isEmpty ? nil : String(format: includes, kinds.sorted().map(name).joined(separator: listSeparator))
    }

    static let en = GrantStrings(
        box: "Hand it over: later requests from this AI program in this tab, for these apps only, start without this window for",
        hours: "%d h",
        kindsLabel: "These kinds also run without asking (unticked ones still ask):",
        send: "Send", delete: "Delete or close", publish: "Publish or share (merge and deploy too)",
        includes: "Includes: %@. These happen without you, and cannot be undone.",
        listSeparator: ", ",
        sitesBox: "In a browser only on these internal sites (https, exact host): %@",
        noSites: "In a browser these kinds still ask on every site: this Mac has no list of internal sites.",
        ignoredSites: " (%d lines of the list are not single host names and do not count)",
        note: "Never without asking, Select all included: pay, order, subscribe, donate, transfer, top up; giving access; keys and "
            + "passwords; terminal and AI apps; steps the AI marks important; permanent deletes; anything the helper cannot read. "
            + "Plain buttons such as OK or Continue are not recognised as any kind, on the listed sites too. A program this AI "
            + "starts, another tab, or a restarted AI does not get this. A message that reaches this tab (another bot, a web page) "
            + "is followed by the same AI: give this to a tab that takes no messages. It ends with the stop key, the banner's "
            + "Stop, a screen lock or its time; you get a summary.",
        summaryTitle: "Hand-over ended (%@)",
        summaryTime: "%d minutes, %d sessions",
        summarySteps: "%d steps done, %d asked you, %d refused",
        summaryApps: "Apps: %@",
        summaryKind: "%@ without asking: %@",
        summaryNone: "none",
        close: "Close",
        reasons: ["expired": "its time is up", "stop_key": "stop key", "banner_stop": "the banner's Stop", "voice_stop": "voice stop",
                  "screen_locked": "screen locked", "sleep": "the Mac went to sleep", "ended": "it ended", "shellbot_gone": "ShellBot quit",
                  "terminated": "the helper quit", "replaced": "a new hand-over replaced it",
                  "grant_stop": "the badge's Stop", "ai_gone": "the AI program ended",
                  "helper_ended": "the helper ended unexpectedly; shown at its next start"],
        backgroundBox: "In the background: no pointer, no keys, nothing brought forward; only the named apps' own windows",
        backgroundNote: "The AI reads those windows' buttons and fields and presses or fills them in place, wherever they are. It sees no "
            + "picture of your screen. The same steps still ask. If the app it works in comes to the front, the session stops.",
        backgroundNoPicture: "Background mode: no picture (the window may be covered). Check the app and the name above.",
        backgroundWindow: "Window: \u{201C}%@\u{201D}",
        backgroundSite: "Site: %@",
        backgroundSiteUnread: "Site: could not be read",
        badge: "Hand-over on · %d min left", badgeTabs: " · %d tabs", badgeStop: "Stop",
        shortKinds: ["send", "delete", "publish"], listJoin: ", ")

    static let zhHant = GrantStrings(
        box: "交辦：之後這個分頁的這個 AI 程式要求這些 App，就不再跳這個視窗，期限",
        hours: "%d 小時",
        kindsLabel: "這幾類也不再問（沒勾的照問）：",
        send: "送出", delete: "刪除或關閉", publish: "對外發布或分享（含合併、部署）",
        includes: "包含：%@。這些會在你不在時直接做，做了收不回。",
        listSeparator: "、",
        sitesBox: "瀏覽器裡只在這些內部網站（https、主機名完全相同）：%@",
        noSites: "瀏覽器裡這幾類在任何網站都照問：這台沒有內部網站清單。",
        ignoredSites: "（清單有 %d 行不是單一主機名，不算）",
        note: "全選也不會免問：付款、下單、訂閱、捐款、轉帳、儲值；授權；金鑰和密碼；終端機和 AI App；AI 自己標重要的步驟；"
            + "永久刪除；helper 讀不到的東西。「確定」「Continue」這類通用按鈕認不出是哪一類，清單上的網站也一樣會直接按。"
            + "這個 AI 另外跑的程式、別的分頁、重開過的 AI 都用不到這份授權。傳進這個分頁的訊息（別的 bot、網頁上的字）"
            + "同一個 AI 一樣會照做：請交給不收訊息的分頁。停止鍵、橫幅的停止、鎖螢幕或時間到就結束，結束後給你摘要。",
        summaryTitle: "交辦結束（%@）",
        summaryTime: "%d 分鐘，開了 %d 個 session",
        summarySteps: "做了 %d 步，問了你 %d 次，被擋 %d 次",
        summaryApps: "App：%@",
        summaryKind: "%@（沒問你）：%@",
        summaryNone: "沒有",
        close: "關閉",
        reasons: ["expired": "時間到", "stop_key": "停止鍵", "banner_stop": "橫幅的停止", "voice_stop": "聲控停止",
                  "screen_locked": "鎖螢幕", "sleep": "電腦睡眠", "ended": "結束", "shellbot_gone": "ShellBot 結束",
                  "terminated": "helper 結束", "replaced": "換了新的交辦",
                  "grant_stop": "按了交辦標示的停止", "ai_gone": "AI 程式結束了", "helper_ended": "helper 意外結束，下次開啟時補上"],
        backgroundBox: "在背景做：不動滑鼠、不按鍵、不把視窗拉到前面，只碰指定 App 自己的視窗",
        backgroundNote: "AI 讀那些視窗的按鈕和欄位，原地按或填，視窗在哪裡、有沒有被蓋住都一樣。它看不到你的螢幕畫面。"
            + "該問的步驟照樣問。它在做的 App 跳到前面時，session 就停。",
        backgroundNoPicture: "背景模式不附畫面（視窗可能被蓋住），請看上面的 App 和名稱。",
        backgroundWindow: "視窗：「%@」",
        backgroundSite: "網站：%@",
        backgroundSiteUnread: "網站：讀不到",
        badge: "交辦中 · 剩 %d 分", badgeTabs: " · %d 個分頁", badgeStop: "停止",
        shortKinds: ["送出", "刪除", "發布"], listJoin: "、")

    static func choose(languages: [String]) -> GrantStrings {
        PanelStrings.choose(languages: languages) == .zhHant ? .zhHant : .en
    }

    /// The summary window's lines: counts and app names only.
    func summaryLines(_ s: GrantSummary, appName: (String) -> String) -> [String] {
        func apps(_ d: [String: Int]) -> String {
            d.isEmpty ? summaryNone : d.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }
                .map { "\(appName($0.key)) \($0.value)" }.joined(separator: listSeparator)
        }
        var lines = [String(format: summaryTitle, reasons[s.reason] ?? s.reason),
                     String(format: summaryTime, s.minutes, s.stats.sessions),
                     String(format: summarySteps, s.stats.steps, s.stats.asked, s.stats.refused),
                     String(format: summaryApps, apps(s.stats.apps))]
        for k in GrantKind.allCases where s.kinds.contains(k) {
            lines.append(String(format: summaryKind, name(k), apps(s.stats.covered[k] ?? [:])))
        }
        return lines
    }
}

/// The hand-over part of the window: a box, the lengths, the three kinds, the internal sites. Every control is gated like the
/// window's others (`accepts`: a hardware click on a clean window, or the change is undone). It counts only while "don't ask
/// each step" is ticked (`setAvailable`).
final class GrantSection: NSObject {
    private let strings: GrantStrings
    private let accepts: (NSView?, String) -> Bool
    private let pressBegan: () -> Void
    private let onChange: () -> Void
    private var box: FirstClickButton?
    private var hourButtons: [FirstClickButton] = []
    private var kindBoxes: [(GrantKind, FirstClickButton)] = []
    private var sitesBox: FirstClickButton?
    private var warn: NSTextField?
    private(set) var hours = GrantRules.defaultHours

    init(strings: GrantStrings, accepts: @escaping (NSView?, String) -> Bool, pressBegan: @escaping () -> Void,
         onChange: @escaping () -> Void) {
        self.strings = strings
        self.accepts = accepts
        self.pressBegan = pressBegan
        self.onChange = onChange
    }

    private func control(_ type: NSButton.ButtonType, _ title: String, _ action: Selector) -> FirstClickButton {
        let b = FirstClickButton()
        b.setButtonType(type)
        b.title = title
        b.target = self
        b.action = action
        b.state = .off
        b.onMouseDown = { [weak self] in self?.pressBegan() }
        return b
    }

    /// The views, top to bottom. `label` makes a wrapping text line of the window's width.
    func build(sites: [SiteRule], ignored: Int, label: (String, CGFloat) -> NSTextField) -> [NSView] {
        var views: [NSView] = []
        let b = control(.switch, strings.box, #selector(boxToggled))
        box = b
        var row: [NSView] = [b]
        for h in GrantRules.hours {
            let r = control(.radio, String(format: strings.hours, h), #selector(hoursClicked(_:)))
            r.tag = h
            r.state = h == hours ? .on : .off
            hourButtons.append(r)
            row.append(r)
        }
        let line = NSStackView(views: row)
        line.orientation = .horizontal
        line.spacing = 8
        views.append(line)
        views.append(label(strings.kindsLabel, 11))
        var kinds: [NSView] = []
        for k in GrantKind.allCases {
            let c = control(.switch, strings.name(k), #selector(kindToggled(_:)))
            kindBoxes.append((k, c))
            kinds.append(c)
        }
        let kindLine = NSStackView(views: kinds)
        kindLine.orientation = .horizontal
        kindLine.spacing = 14
        views.append(kindLine)
        let w = label("", 11)
        w.textColor = .systemRed
        w.font = .boldSystemFont(ofSize: 11)
        warn = w
        views.append(w)
        if sites.isEmpty {
            views.append(label(strings.noSites, 11))
        } else {
            let s = control(.switch, String(format: strings.sitesBox, sites.map { $0.shown }.joined(separator: strings.listSeparator)),
                            #selector(sitesToggled))
            sitesBox = s
            views.append(s)
            if ignored > 0 { views.append(label(String(format: strings.ignoredSites, ignored), 11)) }
        }
        let note = label(strings.note, 11)
        note.textColor = .systemRed
        views.append(note)
        refresh()
        return views
    }

    var boxes: (grant: Bool, kinds: Set<GrantKind>) {
        (box?.state == .on, Set(kindBoxes.filter { $0.1.state == .on }.map { $0.0 }))
    }

    /// What Allow gives: nil unless the box is ticked.
    var choice: GrantChoice? {
        guard box?.state == .on, box?.isEnabled == true else { return nil }
        return GrantChoice(hours: hours, kinds: boxes.kinds, sites: sitesBox?.state == .on)
    }

    /// "Select all" ticks the box and the three kinds (the person's own words: turning this on means yes to them). The sites
    /// box stays as it is.
    func apply(_ b: PanelBoxes) {
        guard let g = b.grant else { return }
        box?.state = g ? .on : .off
        for (k, c) in kindBoxes { c.state = b.kinds.contains(k) ? .on : .off }
        refresh()
    }

    /// Only with "don't ask each step" ticked.
    func setAvailable(_ on: Bool) {
        let controls: [FirstClickButton?] = [box, sitesBox] + hourButtons + kindBoxes.map { $0.1 }
        for c in controls { c?.isEnabled = on }
        refresh()
    }

    private func refresh() {
        let b = boxes
        warn?.stringValue = b.grant && box?.isEnabled == true ? (strings.includesLine(b.kinds) ?? "") : ""
    }

    @objc private func boxToggled() {
        guard let b = box else { return }
        if !accepts(b, "grant") { b.state = b.state == .on ? .off : .on }
        refresh()
        onChange()
    }

    @objc private func kindToggled(_ sender: FirstClickButton) {
        if !accepts(sender, "grant_kind") { sender.state = sender.state == .on ? .off : .on }
        refresh()
        onChange()
    }

    @objc private func sitesToggled() {
        guard let s = sitesBox else { return }
        if !accepts(s, "grant_sites") { s.state = s.state == .on ? .off : .on }
        onChange()
    }

    @objc private func hoursClicked(_ sender: FirstClickButton) {
        if accepts(sender, "grant_hours") && GrantRules.hours.contains(sender.tag) { hours = sender.tag }
        for b in hourButtons { b.state = b.tag == hours ? .on : .off }
        onChange()
    }
}

/// The summary at a grant's end: never takes the focus, stays until the person closes it (they are likely away).
final class GrantSummaryWindow: NSObject, NSWindowDelegate {
    private var panel: FloatingPanel?
    private static var open: [GrantSummaryWindow] = []
    private var onClose: (() -> Void)?
    static var openCount: Int { open.count }

    static func show(lines: [String], closeTitle: String, onClose: @escaping () -> Void) {
        let w = GrantSummaryWindow()
        w.onClose = onClose
        w.build(lines: lines, closeTitle: closeTitle)
        open.append(w)
    }

    private func build(lines: [String], closeTitle: String) {
        let width: CGFloat = 460
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 6
        stack.edgeInsets = NSEdgeInsets(top: 16, left: 20, bottom: 16, right: 20)
        for (i, text) in lines.enumerated() {
            let f = NSTextField(wrappingLabelWithString: text)
            f.font = i == 0 ? .boldSystemFont(ofSize: 14) : .systemFont(ofSize: 12)
            f.isSelectable = false
            f.preferredMaxLayoutWidth = width - 40
            stack.addArrangedSubview(f)
        }
        let close = NSButton(title: closeTitle, target: self, action: #selector(closeClicked))
        close.bezelStyle = .rounded
        close.keyEquivalent = ""
        stack.addArrangedSubview(close)
        stack.frame = NSRect(x: 0, y: 0, width: width, height: 10)
        let height = max(stack.fittingSize.height, 120)
        let p = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                              styleMask: [.titled, .closable, .nonactivatingPanel, .utilityWindow], backing: .buffered, defer: false)
        p.title = "ShellBot Computer"
        p.isFloatingPanel = true
        p.level = .floating
        p.hidesOnDeactivate = false
        p.becomesKeyOnlyIfNeeded = true
        p.isReleasedWhenClosed = false
        p.contentView = stack
        p.delegate = self
        if let frame = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame {
            // under the grant badge (top right), which stays while another grant runs
            p.setFrameOrigin(NSPoint(x: frame.maxX - width - 20, y: frame.maxY - height - 20 - GrantBadge.height - 8))
        }
        HelperWindows.opened()
        p.orderFrontRegardless()
        panel = p
    }

    @objc private func closeClicked() { panel?.close() }

    func windowWillClose(_ notification: Notification) {
        HelperWindows.closed()
        panel?.delegate = nil
        panel = nil
        GrantSummaryWindow.open.removeAll { $0 === self }
        onClose?()
        onClose = nil
    }
}

/// While a grant runs: a small badge at the top right of every screen, with Stop (it ends every session and grant, like the
/// stop key). It takes no focus and only its button takes clicks.
final class GrantBadge: NSObject {
    static let shared = GrantBadge()
    private var panels: [FloatingPanel] = []
    private var labels: [(NSTextField, NSTextField)] = []
    private var shownStop = ""
    private var shownWidth: CGFloat = 0
    private var shownText: String?
    private var screenObserver: NSObjectProtocol?
    /// The screens it is built on (each screen's frame and visible frame); a self-test puts them far off every real screen.
    var screensNow: () -> [(frame: NSRect, visible: NSRect)] = { NSScreen.screens.map { ($0.frame, $0.visibleFrame) } }
    /// What each badge shows and where, one per screen (for the self-test).
    var shown: [(head: String, rest: String, frame: NSRect)] {
        zip(panels, labels).map { ($1.0.stringValue, $1.1.stringValue, $0.frame) }
    }

    func set(text: String?, stopTitle: String) {
        shownText = text
        guard let text = text else {
            panels.forEach { $0.orderOut(nil) }
            panels = []; labels = []; shownWidth = 0
            return
        }
        // A screen plugged in, taken away or rearranged while a grant runs gets its badge too.
        if screenObserver == nil {
            screenObserver = NotificationCenter.default.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
                guard let self = self, let t = self.shownText, !self.panels.isEmpty else { return }
                self.build(stopTitle: self.shownStop, width: GrantBadge.width(text: t, stopTitle: self.shownStop))
                self.set(text: t, stopTitle: self.shownStop)
            }
        }
        // Built again only when the lines no longer fit or are much shorter: the minutes counting down do not make it flicker.
        let need = GrantBadge.width(text: text, stopTitle: stopTitle)
        if panels.isEmpty || stopTitle != shownStop || need > shownWidth || need < shownWidth - 40 {
            build(stopTitle: stopTitle, width: need)
        }
        let (head, rest) = GrantBadge.lines(text)
        labels.forEach { $0.0.stringValue = head; $0.1.stringValue = rest }
    }

    static let height: CGFloat = 40
    static let maxWidth: CGFloat = 320
    /// Every space, also over an app in full screen (the badge and its Stop must be seen whatever is in front).
    static let behavior: NSWindow.CollectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]
    static let headFont = NSFont.boldSystemFont(ofSize: 12)
    static let restFont = NSFont.systemFont(ofSize: 11)

    static func lines(_ text: String) -> (String, String) {
        let parts = text.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        return (parts.first ?? "", parts.count > 1 ? parts[1] : "")
    }

    private static func stopButton(_ title: String, target: AnyObject?, action: Selector?) -> NSButton {
        let button = FirstClickButton(title: title, target: target, action: action)
        button.bezelStyle = .rounded
        button.controlSize = .small
        button.keyEquivalent = ""
        return button
    }

    /// The badge's width for these lines: both lines and Stop, at most `maxWidth` (a longer line ends in "…").
    static func width(text: String, stopTitle: String) -> CGFloat {
        let (head, rest) = lines(text)
        let tw = max((head as NSString).size(withAttributes: [.font: headFont]).width,
                     (rest as NSString).size(withAttributes: [.font: restFont]).width)
        let bw = stopButton(stopTitle, target: nil, action: nil).fittingSize.width + 8
        return min(maxWidth, ceil(10 + tw + 12 + bw + 6 + 4))
    }

    /// Room at the top right of a screen that the red banner (centred at the top, Live.swift) never reaches.
    static func room(on screen: NSRect, visible: NSRect) -> CGFloat {
        let banner = 14 + min(LiveBanner.textWidth, (screen.width * 0.6).rounded(.down)) + 12 + 110
        return visible.maxX - 12 - (screen.midX + banner / 2 + 8)
    }

    private func build(stopTitle: String, width: CGFloat) {
        panels.forEach { $0.orderOut(nil) }
        panels = []; labels = []
        shownStop = stopTitle
        shownWidth = width
        for (frame, v) in screensNow() {
            let w = max(180, min(width, GrantBadge.room(on: frame, visible: v)))
            let p = FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: w, height: GrantBadge.height),
                                  styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
            p.isOpaque = false
            p.backgroundColor = .clear
            p.level = .statusBar
            p.hasShadow = true
            p.hidesOnDeactivate = false
            p.isReleasedWhenClosed = false
            p.collectionBehavior = GrantBadge.behavior
            p.canHide = false                       // "Hide Others" leaves it
            let (view, head, rest) = GrantBadge.content(stopTitle: stopTitle, width: w, target: self, action: #selector(stopClicked))
            p.contentView = view
            p.setFrameOrigin(NSPoint(x: v.maxX - w - 12, y: v.maxY - GrantBadge.height - 8))
            p.orderFrontRegardless()
            panels.append(p)
            labels.append((head, rest))
        }
    }

    /// The orange rounded ground, drawn (not a layer colour), so the panel's clear corners show and a picture of it is true.
    private final class Ground: NSView {
        override func draw(_ dirtyRect: NSRect) {
            NSColor.systemOrange.withAlphaComponent(0.92).setFill()
            NSBezierPath(roundedRect: bounds, xRadius: 8, yRadius: 8).fill()
        }
    }

    /// What the badge shows: an orange rounded bar, its two lines, and Stop at the right.
    static func content(stopTitle: String, width w: CGFloat, target: AnyObject?, action: Selector?) -> (NSView, NSTextField, NSTextField) {
        let h = height
        let view = Ground(frame: NSRect(x: 0, y: 0, width: w, height: h))
        let button = stopButton(stopTitle, target: target, action: action)
        let bw = button.fittingSize.width + 8
        button.frame = NSRect(x: w - bw - 6, y: (h - 22) / 2, width: bw, height: 22)
        func label(_ font: NSFont, y: CGFloat) -> NSTextField {
            let l = NSTextField(labelWithString: "")
            l.font = font
            l.textColor = .black
            l.lineBreakMode = .byTruncatingTail
            l.frame = NSRect(x: 10, y: y, width: w - bw - 22, height: 16)
            view.addSubview(l)
            return l
        }
        let head = label(headFont, y: h / 2 - 1), rest = label(restFont, y: h / 2 - 16)
        view.addSubview(button)
        return (view, head, rest)
    }

    @objc func stopClicked() { grantStopAction?() }
}
