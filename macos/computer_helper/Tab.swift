import Foundation
import Darwin

// A tmux server on the default socket is not enough to be a ShellBot tab: an AI can run
// `tmux new-session -d` there and start a program in a session of its own. A real tab's session has
// an attached tmux client that the ShellBot app started.
//
// Nothing the caller's process tree says is ever executed. The tmux binary and its cdhash come from
// the running image of the trusted ShellBot tab clients, found in the process table:
//   launcher L (ppid 1, passes a strict dynamic check against Paths.shellbotRequirement)
//     > main process P (ppid L, macOS holds L responsible for it)
//       > tmux client C (ppid P, a tmux binary inside Paths.tmuxDirs)
// The tab's server must run that same image; then the binary is started suspended, with its
// responsibility disclaimed, its running image is checked again, and only then it runs.

// MARK: - Step 1: the trusted clients, from the process table (nothing is executed)

struct TrustedTmux: Equatable {
    /// The one binary the trusted clients run, after realpath.
    let path: String
    /// Its running cdhash.
    let cdhash: String
    let clientPids: Set<Int32>
}

enum ClientScan: Equatable {
    case trusted(TrustedTmux)
    case none
    /// The clients run more than one image (a tmux update with an old client still running).
    case changed
}

enum TrustedClients {
    /// Is `path` (after realpath) a tmux binary inside one of the package folders (also after realpath)?
    static func inTmuxDirs(_ path: String, dirs: [String]) -> Bool {
        let real = canonicalPath(path)
        guard real.hasSuffix("/tmux") else { return false }
        return dirs.contains { dir in
            let trimmed = dir.hasSuffix("/") ? String(dir.dropLast()) : dir
            return real.hasPrefix(canonicalPath(trimmed) + "/")
        }
    }

    static func scan(table: ProcessTable, requirement: String, tmuxDirs: [String]) -> ClientScan {
        var launcherOK: [Int32: Bool] = [:]
        func launcherTrusted(_ l: ProcInfo) -> Bool {
            if let known = launcherOK[l.pid] { return known }
            let ok = l.ppid == 1 && table.strictCheck(l.pid, requirement: requirement)
            launcherOK[l.pid] = ok
            return ok
        }
        var found: [(pid: Int32, path: String, hash: String)] = []
        for pid in table.allPids() {
            guard let c = table.info(pid), c.ppid > 1, c.path.hasSuffix("/tmux"), inTmuxDirs(c.path, dirs: tmuxDirs) else { continue }
            guard let p = table.info(c.ppid), p.ppid > 1, let l = table.info(p.ppid) else { continue }
            guard table.responsible(for: p.pid) == l.pid, launcherTrusted(l) else { continue }
            guard let hash = table.runningCDHash(c.pid) else { continue }
            found.append((c.pid, canonicalPath(c.path), hash))
        }
        guard let first = found.first else { return .none }
        if found.contains(where: { $0.hash != first.hash || $0.path != first.path }) { return .changed }
        return .trusted(TrustedTmux(path: first.path, cdhash: first.hash, clientPids: Set(found.map { $0.pid })))
    }
}

// MARK: - tmux output

struct TmuxPane: Equatable {
    let panePid: Int32
    let sessionID: String
    let sessionName: String
    let paneID: String
}

struct TmuxClient: Equatable {
    let clientPid: Int32
    let sessionID: String
    let sessionName: String
}

enum TmuxFormat {
    static let panesArgs = ["list-panes", "-a", "-F", "#{pane_pid}\t#{session_id}\t#{session_name}\t#{pane_id}"]
    static let clientsArgs = ["list-clients", "-F", "#{client_pid}\t#{session_id}\t#{session_name}"]

    static func parsePanes(_ text: String) -> [TmuxPane] {
        text.split(separator: "\n").compactMap { line in
            let f = line.split(separator: "\t", maxSplits: 3, omittingEmptySubsequences: false).map(String.init)
            guard f.count == 4, let pid = Int32(f[0]) else { return nil }
            return TmuxPane(panePid: pid, sessionID: f[1], sessionName: f[2], paneID: f[3])
        }
    }

    static func parseClients(_ text: String) -> [TmuxClient] {
        text.split(separator: "\n").compactMap { line in
            let f = line.split(separator: "\t", maxSplits: 2, omittingEmptySubsequences: false).map(String.init)
            guard f.count == 3, let pid = Int32(f[0]) else { return nil }
            return TmuxClient(clientPid: pid, sessionID: f[1], sessionName: f[2])
        }
    }
}

// MARK: - Step 3: running tmux

enum RunResult: Equatable {
    case output(String)
    /// The file or the started image is not the pinned one. Nothing ran.
    case changed
    case failed
}

protocol TmuxRunner {
    func run(path: String, cdhash: String, arguments: [String]) -> RunResult
}

protocol SocketPeerProbe {
    /// Connects to the unix socket, reads LOCAL_PEERPID and closes. Nil if it cannot.
    func peerPid(ofSocket path: String) -> Int32?
}

// MARK: - The verifier

enum TabResult: Equatable {
    case ok(sessionName: String, sessionID: String)
    case notShellBotTab
    /// The tab's tmux server is not the image the ShellBot clients run, though it sits in a package folder (or the file changed).
    case tmuxChanged
    /// The server is neither the clients' image nor in a package folder.
    case notShellBotTmux
    /// The lookup itself failed (no spawn support, timeout, the socket changed hands). Fails closed.
    case unavailable
}

final class TabVerifier {
    static let cacheSeconds: TimeInterval = 5

    private let table: ProcessTable
    private let runner: TmuxRunner
    private let peer: SocketPeerProbe
    private let now: () -> TimeInterval
    private let socket: String
    private let requirement: String
    private let tmuxDirs: [String]
    private let lock = NSLock()
    private var cache: [PaneIdentity: (at: TimeInterval, result: TabResult)] = [:]

    init(table: ProcessTable, runner: TmuxRunner, peer: SocketPeerProbe,
         now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 },
         socket: String = Paths.tmuxSocket, requirement: String = Paths.shellbotRequirement,
         tmuxDirs: [String] = Paths.tmuxDirs) {
        self.table = table
        self.runner = runner
        self.peer = peer
        self.now = now
        self.socket = socket
        self.requirement = requirement
        self.tmuxDirs = tmuxDirs
    }

    /// `fresh` skips the cache: used when a session is requested. Every later L1+ call reuses a
    /// result at most 5 s old, so a tab whose ShellBot client went away stops working within seconds.
    func verify(_ caller: CallerInfo, fresh: Bool) -> TabResult {
        guard let pane = caller.pane else { return .notShellBotTab }
        let t = now()
        lock.lock()
        if !fresh, let hit = cache[pane], t - hit.at < TabVerifier.cacheSeconds {
            lock.unlock()
            return hit.result
        }
        lock.unlock()
        let result = lookup(pane: pane, serverPath: caller.tmuxServerPath)
        lock.lock()
        cache[pane] = (t, result)
        if cache.count > 64 { cache = cache.filter { t - $0.value.at < TabVerifier.cacheSeconds } }
        lock.unlock()
        return result
    }

    private func lookup(pane: PaneIdentity, serverPath: String?) -> TabResult {
        // 1. The trusted clients, from the process table. Nothing is executed.
        let trusted: TrustedTmux
        switch TrustedClients.scan(table: table, requirement: requirement, tmuxDirs: tmuxDirs) {
        case .none: return .notShellBotTab
        case .changed: return .tmuxChanged
        case .trusted(let t): trusted = t
        }
        // 2. The tab's server must run the very image the clients run. The path is not used to run anything.
        guard table.strictCheck(pane.serverPid, requirement: CodeCheck.cdhashRequirement(trusted.cdhash)) else {
            if let p = serverPath, TrustedClients.inTmuxDirs(p, dirs: tmuxDirs) { return .tmuxChanged }
            return .notShellBotTmux
        }
        // 4a. Whoever answers on the socket is the server we checked.
        guard peer.peerPid(ofSocket: socket) == pane.serverPid else { return .unavailable }
        // 3. Run the pinned binary, suspended, disclaimed and checked (the runner does that).
        var panesText = ""
        var clientsText = ""
        for (args, store) in [(TmuxFormat.panesArgs, 0), (TmuxFormat.clientsArgs, 1)] {
            switch runner.run(path: trusted.path, cdhash: trusted.cdhash, arguments: ["-S", socket] + args) {
            case .output(let text): if store == 0 { panesText = text } else { clientsText = text }
            case .changed: return .tmuxChanged
            case .failed: return .unavailable
            }
        }
        // 4b. Still the same server after the query.
        guard peer.peerPid(ofSocket: socket) == pane.serverPid else { return .unavailable }
        // 5. The tmux output is not taken on its own word.
        guard let root = table.info(pane.rootPid), root.ppid == pane.serverPid else { return .notShellBotTab }
        guard let row = TmuxFormat.parsePanes(panesText).first(where: { $0.panePid == pane.rootPid }) else { return .notShellBotTab }
        let attached = TmuxFormat.parseClients(clientsText).contains {
            $0.sessionID == row.sessionID && trusted.clientPids.contains($0.clientPid)
        }
        return attached ? .ok(sessionName: row.sessionName, sessionID: row.sessionID) : .notShellBotTab
    }
}

// MARK: - The real runner and peer probe

typealias DisclaimFn = @convention(c) (UnsafeMutablePointer<posix_spawnattr_t?>, Int32) -> Int32

/// Starts the pinned tmux without Foundation's Process: a Process child keeps the helper as its
/// responsible process (measured), so it would run under the helper's permissions. Here the child is
/// started suspended with its responsibility disclaimed, its running image is checked against the pin,
/// and only then is it resumed.
struct SystemTmuxRunner: TmuxRunner {
    static let timeoutSeconds: Double = 2

    func run(path: String, cdhash: String, arguments: [String]) -> RunResult {
        let pin = CodeCheck.cdhashRequirement(cdhash)
        // The file first: an unsigned script or a different binary is never started.
        guard CodeCheck.staticPasses(path: path, requirement: pin) else { return .changed }
        guard let sym = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "responsibility_spawnattrs_setdisclaim") else { return .failed }
        let disclaim = unsafeBitCast(sym, to: DisclaimFn.self)

        var fds: [Int32] = [0, 0]
        guard pipe(&fds) == 0 else { return .failed }
        let (readFd, writeFd) = (fds[0], fds[1])
        defer { close(readFd) }

        var attr: posix_spawnattr_t?
        posix_spawnattr_init(&attr)
        defer { posix_spawnattr_destroy(&attr) }
        guard posix_spawnattr_setflags(&attr, Int16(POSIX_SPAWN_START_SUSPENDED)) == 0,
              disclaim(&attr, 1) == 0 else { close(writeFd); return .failed }

        var actions: posix_spawn_file_actions_t?
        posix_spawn_file_actions_init(&actions)
        defer { posix_spawn_file_actions_destroy(&actions) }
        posix_spawn_file_actions_addopen(&actions, 0, "/dev/null", O_RDONLY, 0)
        posix_spawn_file_actions_adddup2(&actions, writeFd, 1)
        posix_spawn_file_actions_addopen(&actions, 2, "/dev/null", O_WRONLY, 0)
        posix_spawn_file_actions_addclose(&actions, readFd)
        posix_spawn_file_actions_addclose(&actions, writeFd)

        // Nothing is inherited: the child gets exactly these two variables.
        let argvStrings = [path] + arguments
        var argv: [UnsafeMutablePointer<CChar>?] = argvStrings.map { strdup($0) } + [nil]
        var envp: [UnsafeMutablePointer<CChar>?] = [strdup("PATH=/usr/bin:/bin"), strdup("LANG=en_US.UTF-8"), nil]
        defer { for p in argv + envp { free(p) } }

        var pid: pid_t = 0
        let rc = posix_spawn(&pid, path, &actions, &attr, &argv, &envp)
        close(writeFd)
        guard rc == 0, pid > 0 else { return .failed }

        // The image that will run, not the file that was checked: a swap in between does not help.
        guard CodeCheck.dynamicPasses(pid: pid, requirement: pin) else {
            kill(pid, SIGKILL)
            var st: Int32 = 0
            waitpid(pid, &st, 0)
            return .changed
        }
        kill(pid, SIGCONT)

        var data = Data()
        var buf = [UInt8](repeating: 0, count: 4096)
        let deadline = Date().addingTimeInterval(SystemTmuxRunner.timeoutSeconds)
        while true {
            let left = deadline.timeIntervalSinceNow
            if left <= 0 { return abort(pid) }
            var pfd = pollfd(fd: readFd, events: Int16(POLLIN), revents: 0)
            let r = poll(&pfd, 1, Int32(max(1, left * 1000)))
            if r < 0 { if errno == EINTR { continue }; return abort(pid) }
            if r == 0 { return abort(pid) }
            let n = read(readFd, &buf, buf.count)
            if n < 0 { if errno == EINTR { continue }; return abort(pid) }
            if n == 0 { break }
            data.append(buf, count: n)
            if data.count > 1 << 20 { return abort(pid) }
        }
        var status: Int32 = 0
        // The pipe closed; the child is exiting. Reap it without hanging.
        for _ in 0..<20 {
            let w = waitpid(pid, &status, WNOHANG)
            if w == pid { return (status & 0x7f) == 0 && ((status >> 8) & 0xff) == 0 ? .output(String(decoding: data, as: UTF8.self)) : .failed }
            usleep(50_000)
        }
        return abort(pid)
    }

    private func abort(_ pid: pid_t) -> RunResult {
        kill(pid, SIGKILL)
        var st: Int32 = 0
        waitpid(pid, &st, 0)
        return .failed
    }
}

struct SystemSocketPeerProbe: SocketPeerProbe {
    func peerPid(ofSocket path: String) -> Int32? {
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        guard bytes.count <= MemoryLayout.size(ofValue: addr.sun_path) else { return nil }
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in
            for (i, b) in bytes.enumerated() { raw[i] = UInt8(bitPattern: b) }
        }
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return nil }
        defer { close(fd) }
        var tv = timeval(tv_sec: 1, tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let ok = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(fd, $0, len) }
        }
        guard ok == 0 else { return nil }
        return socketPeerPid(of: fd)
    }
}
