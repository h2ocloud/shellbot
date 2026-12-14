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

    func dismissPanel(panelId: String) {
        DispatchQueue.main.async { [self] in
            panelLock.lock()
            let c = panels[panelId]
            panelLock.unlock()
            c?.dismiss()
        }
    }
}
