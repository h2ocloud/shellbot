import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

struct RunningApp: Equatable {
    let name: String
    let bundleID: String
    let pid: Int32
    let active: Bool
}

/// Everything the request handler needs from the machine. The real one talks to AppKit; the unit
/// tests use a fake, so the handler can be tested without a window or a permission.
protocol Services: AnyObject {
    var accessibility: Bool { get }
    var screenRecording: Bool { get }
    var stopKeyOK: Bool { get }
    func lookupApps(bundleIDs: [String]) -> [AppFact]
    func runningApps(bundleIDs: Set<String>) -> [RunningApp]
    func paneFacts(for caller: CallerInfo) -> PaneFacts
    func languages() -> [String]
    /// Shows a panel (an approval or a hand-over) under `panelId`; later calls `onResult` once, on any thread.
    func presentPanel(panelId: String, model: PanelModel, onResult: @escaping (PanelResult) -> Void,
                      onIgnored: @escaping (String) -> Void)
    func dismissPanel(panelId: String)
    /// "Hand it all over": after `seconds`, a step's panel still open is closed as `.unanswered` (its onResult gets it).
    /// Nothing when it was answered before.
    func closeUnanswered(panelId: String, after seconds: TimeInterval)
    /// The internal sites list as text (GrantRules.parseSites), or nil when there is none. Read for each session window.
    func internalSitesText() -> String?
    /// The summary at a grant's end: a window that does not take the focus and stays until closed.
    /// `onClose`: the person closed it (its kept copy can go).
    func presentGrantSummary(lines: [String], closeTitle: String, onClose: @escaping () -> Void)
    /// The badge while a grant runs (nil: none).
    func setGrantBadge(text: String?, stopTitle: String)
    /// Summary windows on the screen now.
    var summariesOpen: Int { get }
}

final class RealServices: Services {
    var stopKeyOK = false
    private var panels: [String: ApprovalPanelController] = [:]
    private let panelLock = NSLock()
    private let table = SystemProcessTable()

    // Non-prompting checks only. The prompting variants are never called.
    var accessibility: Bool { AXIsProcessTrusted() }
    var screenRecording: Bool { CGPreflightScreenCaptureAccess() }

    func lookupApps(bundleIDs: [String]) -> [AppFact] {
        bundleIDs.map { id in
            guard let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: id) else {
                return AppFact(bundleID: id, name: nil)
            }
            let bundle = Bundle(url: url)
            let name = (bundle?.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String)
                ?? (bundle?.object(forInfoDictionaryKey: "CFBundleName") as? String)
                ?? url.deletingPathExtension().lastPathComponent
            return AppFact(bundleID: id, name: name)
        }
    }

    func runningApps(bundleIDs: Set<String>) -> [RunningApp] {
        NSWorkspace.shared.runningApplications.compactMap { app in
            guard let id = app.bundleIdentifier, bundleIDs.contains(id) else { return nil }
            return RunningApp(name: app.localizedName ?? id, bundleID: id, pid: app.processIdentifier,
                              active: app.isActive)
        }
    }

    func paneFacts(for caller: CallerInfo) -> PaneFacts {
        guard let root = caller.paneRootPid else { return PaneFacts(command: "?", cwd: "?") }
        return PaneFactsReader.read(rootPid: root, rootPath: caller.paneRootPath, table: table)
    }

    func languages() -> [String] { Locale.preferredLanguages }

    func presentPanel(panelId: String, model: PanelModel, onResult: @escaping (PanelResult) -> Void,
                      onIgnored: @escaping (String) -> Void) {
        DispatchQueue.main.async { [self] in
            let controller = ApprovalPanelController(model: model, onResult: { [weak self] result in
                self?.panelLock.lock()
                self?.panels.removeValue(forKey: panelId)
                self?.panelLock.unlock()
                onResult(result)
            }, onIgnored: onIgnored)
            panelLock.lock()
            panels[panelId] = controller
            panelLock.unlock()
            controller.show()
        }
    }

    func closeUnanswered(panelId: String, after seconds: TimeInterval) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [self] in
            panelLock.lock()
            let c = panels[panelId]
            panelLock.unlock()
            c?.closeUnanswered()
        }
    }

    func dismissPanel(panelId: String) {
        DispatchQueue.main.async { [self] in
            panelLock.lock()
            let c = panels[panelId]
            panelLock.unlock()
            c?.dismiss()
        }
    }

    /// At most 64 KB of a regular file in the helper's own folder; a link or anything else is no list.
    func internalSitesText() -> String? {
        let path = Paths.base + "/" + GrantRules.sitesFile
        guard let attrs = try? FileManager.default.attributesOfItem(atPath: path),
              attrs[.type] as? FileAttributeType == .typeRegular,
              let size = attrs[.size] as? NSNumber, size.intValue <= 65_536,
              let data = FileManager.default.contents(atPath: path) else { return nil }
        return String(data: data, encoding: .utf8)
    }

    func presentGrantSummary(lines: [String], closeTitle: String, onClose: @escaping () -> Void) {
        DispatchQueue.main.async { GrantSummaryWindow.show(lines: lines, closeTitle: closeTitle, onClose: onClose) }
    }
    func setGrantBadge(text: String?, stopTitle: String) {
        DispatchQueue.main.async { GrantBadge.shared.set(text: text, stopTitle: stopTitle) }
    }
    /// Read on the main thread (the idle timer), where the windows open and close.
    var summariesOpen: Int { GrantSummaryWindow.openCount }
}
