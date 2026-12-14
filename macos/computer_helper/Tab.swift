import Foundation
import Security

// A tmux server on the default socket is not enough to be a ShellBot tab: an AI can run
// `tmux new-session -d` there and start a program in a session of its own. A real tab's session
// has an attached tmux client that the ShellBot app started, and that client's responsible process
// is the app. The helper looks all of this up itself, from the tmux server and the process table.

@_silgen_name("responsibility_get_pid_responsible_for_pid")
func responsiblePid(_ pid: pid_t) -> pid_t

struct TmuxPane: Equatable {
    let panePid: Int32
    let session: String
    let paneID: String
}

struct TmuxClient: Equatable {
    let clientPid: Int32
    let session: String
}

protocol TabInspector {
    func panes(serverPath: String, socket: String) -> [TmuxPane]?
    func clients(serverPath: String, socket: String) -> [TmuxClient]?
    /// The process macOS holds responsible for `pid`, or 0.
    func responsible(for pid: Int32) -> Int32
    /// The code-signing identifier of a running process, or nil.
    func codeIdentifier(of pid: Int32) -> String?
}

enum TabResult: Equatable {
    case ok(session: String)
    case notShellBotTab
    /// The tmux lookup itself failed (no binary, timeout). Fails closed.
    case unavailable
}

final class TabVerifier {
    static let cacheSeconds: TimeInterval = 5

    private let inspector: TabInspector
    private let now: () -> TimeInterval
    private let socket: String
    private let appIdentifier: String
    private let lock = NSLock()
    private var cache: [PaneIdentity: (at: TimeInterval, result: TabResult)] = [:]

    init(inspector: TabInspector, now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 },
         socket: String = Paths.tmuxSocket, appIdentifier: String = Paths.shellbotCodeIdentifier) {
        self.inspector = inspector
        self.now = now
        self.socket = socket
        self.appIdentifier = appIdentifier
    }

    /// `fresh` skips the cache: used when a session is requested. Every later L1+ call reuses a
    /// result at most 5 s old, so a tab whose ShellBot client went away stops working within seconds.
    func verify(_ caller: CallerInfo, fresh: Bool) -> TabResult {
        guard let pane = caller.pane, let server = caller.tmuxServerPath else { return .notShellBotTab }
        let t = now()
        lock.lock()
        if !fresh, let hit = cache[pane], t - hit.at < TabVerifier.cacheSeconds {
            lock.unlock()
            return hit.result
        }
        lock.unlock()
        let result = lookup(pane: pane, serverPath: server)
        lock.lock()
        cache[pane] = (t, result)
        if cache.count > 64 { cache = cache.filter { t - $0.value.at < TabVerifier.cacheSeconds } }
        lock.unlock()
        return result
    }

    private func lookup(pane: PaneIdentity, serverPath: String) -> TabResult {
        guard let panes = inspector.panes(serverPath: serverPath, socket: socket),
              let clients = inspector.clients(serverPath: serverPath, socket: socket) else { return .unavailable }
        guard let row = panes.first(where: { $0.panePid == pane.rootPid }) else { return .notShellBotTab }
        for c in clients where c.session == row.session {
            let owner = inspector.responsible(for: c.clientPid)
            if owner > 1, inspector.codeIdentifier(of: owner) == appIdentifier { return .ok(session: row.session) }
        }
        return .notShellBotTab
    }
}

// MARK: - The real inspector

struct SystemTabInspector: TabInspector {
    func panes(serverPath: String, socket: String) -> [TmuxPane]? {
        guard let text = run(serverPath, ["-S", socket, "list-panes", "-a", "-F", "#{pane_pid}\t#{session_name}\t#{pane_id}"]) else { return nil }
        return text.split(separator: "\n").compactMap { line in
            let f = line.split(separator: "\t", maxSplits: 2, omittingEmptySubsequences: false).map(String.init)
            guard f.count == 3, let pid = Int32(f[0]) else { return nil }
            return TmuxPane(panePid: pid, session: f[1], paneID: f[2])
        }
    }

    func clients(serverPath: String, socket: String) -> [TmuxClient]? {
        guard let text = run(serverPath, ["-S", socket, "list-clients", "-F", "#{client_pid}\t#{session_name}"]) else { return nil }
        return text.split(separator: "\n").compactMap { line in
            let f = line.split(separator: "\t", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
            guard f.count == 2, let pid = Int32(f[0]) else { return nil }
            return TmuxClient(clientPid: pid, session: f[1])
        }
    }

    func responsible(for pid: Int32) -> Int32 { responsiblePid(pid) }

    func codeIdentifier(of pid: Int32) -> String? {
        copySigningInfo(pid)?[kSecCodeInfoIdentifier as String] as? String
    }

    /// Runs the tmux server's own binary with an explicit, minimal environment (nothing inherited,
    /// no TMUX variables) and gives it 2 seconds.
    private func run(_ path: String, _ arguments: [String]) -> String? {
        guard FileManager.default.isExecutableFile(atPath: path) else { return nil }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: path)
        p.arguments = arguments
        p.environment = ["PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = FileHandle.nullDevice
        p.standardInput = FileHandle.nullDevice
        let exited = DispatchSemaphore(value: 0)
        p.terminationHandler = { _ in exited.signal() }
        do { try p.run() } catch { return nil }
        var data = Data()
        let reader = DispatchGroup()
        reader.enter()
        DispatchQueue.global().async {
            data = out.fileHandleForReading.readDataToEndOfFile()
            reader.leave()
        }
        if exited.wait(timeout: .now() + 2) == .timedOut {
            p.terminate()
            if exited.wait(timeout: .now() + 0.5) == .timedOut { kill(p.processIdentifier, SIGKILL) }
            return nil
        }
        guard reader.wait(timeout: .now() + 1) == .success, p.terminationStatus == 0 else { return nil }
        return String(decoding: data, as: UTF8.self)
    }
}
