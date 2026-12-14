import Dispatch
import Foundation

// The helper ends with ShellBot (design §1 row 1, test d).
//
// At start-up it looks for the trusted ShellBot launchers: the same rule as the tab check
// (TrustedClients.isLauncher: parent is launchd, strict dynamic check against Paths.shellbotRequirement).
// It watches each with a kqueue exit event. When the last one is gone, everything ends: sessions, pending
// approvals and hand-overs as cancelled (no cooldown), then the process exits. A launcher that shows up
// later does not matter: the gateway starts the helper again on its next call.

/// Watches one process for its exit. The real one is a kqueue process source; a test fakes it.
protocol ExitWatcher {
    /// Calls `onExit` (on any queue, once) when the process exits. False: the process is already gone.
    func watch(pid: Int32, onExit: @escaping () -> Void) -> Bool
}

final class SystemExitWatcher: ExitWatcher {
    private var sources: [DispatchSourceProcess] = []
    private let lock = NSLock()
    private let queue: DispatchQueue

    init(queue: DispatchQueue = .main) { self.queue = queue }

    func watch(pid: Int32, onExit: @escaping () -> Void) -> Bool {
        let source = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: queue)
        source.setEventHandler(handler: onExit)
        source.resume()
        lock.lock(); sources.append(source); lock.unlock()
        // The process may have gone between the scan and the registration: no event will ever come then.
        return kill(pid, 0) == 0 || errno == EPERM
    }
}

final class ShellBotLifetime {
    static let goneNote = "helper_exit:shellbot_gone"
    static let noneNote = "helper_exit:no_shellbot"

    enum Start: Equatable {
        case noShellBot
        case watching(Set<Int32>)
    }

    private let table: ProcessTable
    private let requirement: String
    private let watcher: ExitWatcher
    private let onEnd: (String) -> Void
    private let lock = NSLock()
    private var alive: Set<Int32> = []
    private var ended = false

    /// `onEnd` gets the log note once; the caller ends everything and exits (the tests pass a recorder).
    init(table: ProcessTable, requirement: String = Paths.shellbotRequirement, watcher: ExitWatcher,
         onEnd: @escaping (String) -> Void) {
        self.table = table
        self.requirement = requirement
        self.watcher = watcher
        self.onEnd = onEnd
    }

    /// An app bundle's launcher lives in `<name>.app/Contents/MacOS/`. A strict dynamic check costs a
    /// millisecond or two, and hundreds of programs have launchd as parent: only the ones that could be
    /// a ShellBot launcher are checked. This only narrows what the real rule is asked about.
    static func couldBeLauncher(_ path: String) -> Bool { path.contains(".app/Contents/MacOS/") }

    /// Every trusted launcher in the process table.
    func launchers() -> [Int32] {
        table.allPids().compactMap { pid -> Int32? in
            guard let info = table.info(pid), info.ppid == 1, ShellBotLifetime.couldBeLauncher(info.path),
                  TrustedClients.isLauncher(info, table: table, requirement: requirement) else { return nil }
            return pid
        }.sorted()
    }

    /// Finds the launchers and starts watching them. With none, ends at once with `helper_exit:no_shellbot`.
    @discardableResult
    func start() -> Start {
        let found = launchers()
        if found.isEmpty {
            finish(ShellBotLifetime.noneNote)
            return .noShellBot
        }
        lock.lock(); alive = Set(found); lock.unlock()
        for pid in found {
            if !watcher.watch(pid: pid, onExit: { [weak self] in self?.exited(pid) }) { exited(pid) }
        }
        return .watching(Set(found))
    }

    func exited(_ pid: Int32) {
        lock.lock()
        alive.remove(pid)
        let last = alive.isEmpty
        lock.unlock()
        if last { finish(ShellBotLifetime.goneNote) }
    }

    private func finish(_ note: String) {
        lock.lock()
        let first = !ended
        ended = true
        lock.unlock()
        if first { onEnd(note) }
    }
}
