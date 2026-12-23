import Foundation
import Darwin
import Security

// Who is on the other end of the socket. The helper works this out itself from the process
// tree: LOCAL_PEERPID, then the ancestors up to the tmux server. Nothing the caller says about
// itself is used.

enum AIKind: String {
    case claude, codex, pi, grok, agy, opencode, unknown
}

/// The one table that maps a running program to an AI kind.
/// A rule matches a process when its basename is in `basenames`, its path contains one of
/// `pathContains`, or the process is one of `interpreters` (for example node) whose argv holds one
/// of `argvContains`. `teamID` is the code-signing Team ID the program must carry: a mismatch, no
/// Team ID or a failed lookup makes the caller `unknown`. A rule with no `teamID` has nothing to
/// verify (an unsigned script, an ad-hoc binary): the kind is kept but marked unverified.
struct AIRule {
    let kind: AIKind
    let basenames: [String]
    let pathContains: [String]
    let interpreters: [String]
    let argvContains: [String]
    let teamID: String?

    init(_ kind: AIKind, basenames: [String] = [], pathContains: [String] = [], interpreters: [String] = [],
         argvContains: [String] = [], teamID: String?) {
        self.kind = kind
        self.basenames = basenames
        self.pathContains = pathContains
        self.interpreters = interpreters
        self.argvContains = argvContains
        self.teamID = teamID
    }
}

enum AITable {
    static let rules: [AIRule] = [
        AIRule(.claude, basenames: ["claude"], pathContains: ["/claude/versions/"], teamID: "Q6L2SF6YDW"),
        // The native binary inside the npm package. The `codex` on PATH is a node script that spawns it.
        AIRule(.codex, basenames: ["codex"], teamID: "2DC432GLL2"),
        AIRule(.grok, basenames: ["grok"], teamID: "5Y6N3AJ54S"),
        AIRule(.agy, basenames: ["agy"], teamID: "EQHXZ8M8AV"),
        // A node script, unsigned: recognised from node's argv, never verified.
        AIRule(.pi, basenames: ["pi"], interpreters: ["node"], argvContains: ["/pi-coding-agent/"], teamID: nil),
        // Ad-hoc signed: nothing to verify.
        AIRule(.opencode, basenames: ["opencode"], teamID: nil),
    ]

    static var claudeTeamID: String { rules.first { $0.kind == .claude }?.teamID ?? "" }

    struct Match {
        let rule: AIRule
        /// What the panel shows as the program: the path, plus the script argument for an interpreter match.
        let display: String
    }

    /// `args` is only called when the process is an interpreter some rule cares about.
    static func match(path: String, args: () -> [String]?) -> Match? {
        let base = (path as NSString).lastPathComponent
        for rule in rules {
            if rule.basenames.contains(base) { return Match(rule: rule, display: path) }
            if rule.pathContains.contains(where: { path.contains($0) }) { return Match(rule: rule, display: path) }
        }
        for rule in rules where rule.interpreters.contains(base) {
            guard let argv = args() else { continue }
            if let hit = argv.first(where: { arg in rule.argvContains.contains { arg.contains($0) } }) {
                return Match(rule: rule, display: path + " " + hit)
            }
        }
        return nil
    }

    static func kind(path: String) -> AIKind { match(path: path, args: { nil })?.rule.kind ?? .unknown }
}

enum CallerKind: String {
    case inTab = "in_tab"
    case notInTab = "not_in_tab"
}

struct ProcInfo {
    let pid: Int32
    let ppid: Int32
    /// Start time in microseconds since the epoch: with the pid it tells one process from a later one with a reused pid.
    let start: Int64
    let path: String
}

enum Signing: Equatable {
    case unsigned          // no Team ID (unsigned or ad-hoc)
    case team(String)
    case lookupFailed
}

struct UnixSocket: Equatable {
    let pcb: UInt64
    let connPcb: UInt64
    let path: String
}

extension ProcessTable {
    /// The same process still runs: its pid is there and started at `start` (a reused pid has another start).
    func isAlive(_ pid: Int32, start: Int64) -> Bool { info(pid)?.start == start }
}

protocol ProcessTable {
    func info(_ pid: Int32) -> ProcInfo?
    func signing(_ pid: Int32) -> Signing
    /// Paths of the unix sockets the process has bound.
    func socketPaths(_ pid: Int32) -> [String]
    /// The process's unix sockets with their kernel control-block addresses: `pcb` is this socket's own,
    /// `connPcb` the one it is connected to (0 if none). Two ends of one connection point at each other.
    func unixSockets(_ pid: Int32) -> [UnixSocket]
    /// argv of the process (not its environment), or nil.
    func args(_ pid: Int32) -> [String]?
    /// Every pid on the machine.
    func allPids() -> [Int32]
    /// Strict dynamic check of the running process against a code requirement.
    func strictCheck(_ pid: Int32, requirement: String) -> Bool
    /// The cdhash of the image the process is running.
    func runningCDHash(_ pid: Int32) -> String?
    /// The process macOS holds responsible for `pid`, or 0.
    func responsible(for pid: Int32) -> Int32
}

/// Compares two paths after realpath (/tmp is a symlink to /private/tmp). A path that does not exist
/// is canonicalised through its folder, then taken as written.
func canonicalPath(_ path: String) -> String {
    func real(_ p: String) -> String? {
        var buf = [CChar](repeating: 0, count: Int(PATH_MAX))
        return realpath(p, &buf) != nil ? String(cString: buf) : nil
    }
    if let r = real(path) { return r }
    let dir = (path as NSString).deletingLastPathComponent
    if let r = real(dir) { return r + "/" + (path as NSString).lastPathComponent }
    return path
}

struct CallerInfo {
    let peerPid: Int32
    let kind: CallerKind
    let pane: PaneIdentity?
    let ai: AIKind
    let aiPath: String?
    let aiTeamID: String?
    /// True only when the program's code signature was checked against the Team ID in AITable.
    let verified: Bool
    let paneRootPid: Int32?
    let paneRootPath: String?
    /// Set when the caller is refused as "not in a tab" for a reason worth its own log decision.
    let refusalNote: String?
    /// Path of the tmux server binary, as the helper resolved it; used to ask that server about the pane.
    let tmuxServerPath: String?
    /// The connecting program's and the AI program's pid and start time, from the helper's own process lookup: a grant is
    /// given to these two (CallerBinding), so another program in the same tab does not get it.
    var binding: CallerBinding?

    init(peerPid: Int32, kind: CallerKind, pane: PaneIdentity?, ai: AIKind, aiPath: String?, aiTeamID: String?,
         verified: Bool = false, paneRootPid: Int32?, paneRootPath: String?, refusalNote: String? = nil, tmuxServerPath: String? = nil,
         binding: CallerBinding? = nil) {
        self.binding = binding
        self.peerPid = peerPid
        self.kind = kind
        self.pane = pane
        self.ai = ai
        self.aiPath = aiPath
        self.aiTeamID = aiTeamID
        self.verified = verified
        self.paneRootPid = paneRootPid
        self.paneRootPath = paneRootPath
        self.refusalNote = refusalNote
        self.tmuxServerPath = tmuxServerPath
    }

    static func notInTab(peerPid: Int32, note: String? = nil) -> CallerInfo {
        CallerInfo(peerPid: peerPid, kind: .notInTab, pane: nil, ai: .unknown, aiPath: nil,
                   aiTeamID: nil, verified: false, paneRootPid: nil, paneRootPath: nil, refusalNote: note)
    }
}

enum CallerIdentifier {
    static let maxDepth = 64
    static let foreignTmuxNote = "not_shellbot_tmux"

    /// Only the tmux server that listens on `tmuxSocket` (ShellBot's own, the per-user default) makes a tab.
    static func identify(peerPid: Int32, table: ProcessTable, tmuxSocket: String = Paths.tmuxSocket) -> CallerInfo {
        var chain: [ProcInfo] = []
        var server: ProcInfo?
        var pid = peerPid
        for _ in 0..<maxDepth {
            guard pid > 1, let info = table.info(pid) else { break }
            if info.path.hasSuffix("/tmux") && info.ppid == 1 {
                server = info
                break
            }
            chain.append(info)
            pid = info.ppid
        }
        guard let srv = server, let root = chain.last else { return .notInTab(peerPid: peerPid) }
        let expected = canonicalPath(tmuxSocket)
        guard table.socketPaths(srv.pid).contains(where: { canonicalPath($0) == expected }) else {
            return .notInTab(peerPid: peerPid, note: foreignTmuxNote)
        }
        let pane = PaneIdentity(serverPid: srv.pid, rootPid: root.pid, rootStart: root.start)

        // The first match walking up from the peer decides the AI kind; its signature then has to fit the table.
        var ai = AIKind.unknown
        var aiPath: String?
        var teamID: String?
        var verified = false
        var aiProc: ProcInfo?
        for p in chain {
            guard let m = AITable.match(path: p.path, args: { table.args(p.pid) }) else { continue }
            aiPath = m.display
            aiProc = p
            if let required = m.rule.teamID {
                // A strict dynamic check of the running image; any failure or error is "unknown".
                if table.strictCheck(p.pid, requirement: CodeCheck.teamRequirement(required)) {
                    ai = m.rule.kind
                    verified = true
                    teamID = required
                }
            } else {
                ai = m.rule.kind
                if case .team(let t) = table.signing(p.pid) { teamID = t }   // display only
            }
            break
        }
        // chain[0] is the connecting program itself; the AI program is the first match above it (it may be the same one)
        let binding = aiProc.map { CallerBinding(peerPid: chain[0].pid, peerStart: chain[0].start, aiPid: $0.pid, aiStart: $0.start) }
        return CallerInfo(peerPid: peerPid, kind: .inTab, pane: pane, ai: ai, aiPath: aiPath,
                          aiTeamID: teamID, verified: verified, paneRootPid: root.pid, paneRootPath: root.path,
                          tmuxServerPath: srv.path, binding: binding)
    }
}

// MARK: - The real process table

struct SystemProcessTable: ProcessTable {
    func info(_ pid: Int32) -> ProcInfo? {
        var kp = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        guard sysctl(&mib, 4, &kp, &size, nil, 0) == 0, size > 0, kp.kp_proc.p_pid == pid else { return nil }
        var buf = [CChar](repeating: 0, count: 4096)
        let n = proc_pidpath(pid, &buf, UInt32(buf.count))
        let path = n > 0 ? String(cString: buf) : "?"
        let tv = kp.kp_proc.p_starttime
        return ProcInfo(pid: pid, ppid: kp.kp_eproc.e_ppid,
                        start: Int64(tv.tv_sec) * 1_000_000 + Int64(tv.tv_usec), path: path)
    }

    func signing(_ pid: Int32) -> Signing {
        var cfInfo: CFDictionary?
        var staticCode: SecStaticCode?
        guard let guest = CodeCheck.guest(pid),
              SecCodeCopyStaticCode(guest, SecCSFlags(rawValue: 0), &staticCode) == errSecSuccess,
              let sc = staticCode else { return .lookupFailed }
        let status = SecCodeCopySigningInformation(sc, SecCSFlags(rawValue: kSecCSSigningInformation), &cfInfo)
        if status == errSecCSUnsigned { return .unsigned }
        guard status == errSecSuccess, let dict = cfInfo as? [String: Any] else { return .lookupFailed }
        if let team = dict[kSecCodeInfoTeamIdentifier as String] as? String, !team.isEmpty { return .team(team) }
        return .unsigned
    }
}

extension SystemProcessTable {
    func allPids() -> [Int32] {
        let n = proc_listallpids(nil, 0)
        guard n > 0 else { return [] }
        var pids = [Int32](repeating: 0, count: Int(n) + 64)
        let got = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<Int32>.stride))
        guard got > 0 else { return [] }
        return pids.prefix(Int(got)).filter { $0 > 0 }
    }

    func strictCheck(_ pid: Int32, requirement: String) -> Bool { CodeCheck.dynamicPasses(pid: pid, requirement: requirement) }
    func runningCDHash(_ pid: Int32) -> String? { CodeCheck.runningCDHash(pid: pid) }
    func responsible(for pid: Int32) -> Int32 { responsiblePid(pid) }

    func socketPaths(_ pid: Int32) -> [String] {
        var paths: [String] = []
        for sock in unixSockets(pid) where !sock.path.isEmpty && !paths.contains(sock.path) { paths.append(sock.path) }
        return paths
    }

    func unixSockets(_ pid: Int32) -> [UnixSocket] {
        let bytes = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, nil, 0)
        guard bytes > 0 else { return [] }
        let count = Int(bytes) / MemoryLayout<proc_fdinfo>.stride + 16
        var fds = [proc_fdinfo](repeating: proc_fdinfo(), count: count)
        let got = proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &fds, Int32(count * MemoryLayout<proc_fdinfo>.stride))
        guard got > 0 else { return [] }
        var out: [UnixSocket] = []
        for fd in fds.prefix(Int(got) / MemoryLayout<proc_fdinfo>.stride) where fd.proc_fdtype == UInt32(PROX_FDTYPE_SOCKET) {
            var info = socket_fdinfo()
            let size = Int32(MemoryLayout<socket_fdinfo>.size)
            guard proc_pidfdinfo(pid, fd.proc_fd, PROC_PIDFDSOCKETINFO, &info, size) == size,
                  info.psi.soi_kind == Int32(SOCKINFO_UN) else { continue }
            let path = withUnsafeBytes(of: &info.psi.soi_proto.pri_un.unsi_addr.ua_sun.sun_path) { raw -> String in
                guard let base = raw.baseAddress?.assumingMemoryBound(to: CChar.self) else { return "" }
                return String(cString: base)
            }
            out.append(UnixSocket(pcb: info.psi.soi_pcb, connPcb: info.psi.soi_proto.pri_un.unsi_conn_pcb, path: path))
        }
        return out
    }

    /// argv only. The environment that follows it in the same buffer is never parsed.
    func args(_ pid: Int32) -> [String]? {
        var size = 512 * 1024
        var buf = [UInt8](repeating: 0, count: size)
        var mib: [Int32] = [CTL_KERN, KERN_PROCARGS2, pid]
        guard sysctl(&mib, 3, &buf, &size, nil, 0) == 0, size > MemoryLayout<Int32>.size else { return nil }
        let argc = Int(buf.withUnsafeBytes { $0.load(as: Int32.self) })
        var i = MemoryLayout<Int32>.size
        while i < size && buf[i] != 0 { i += 1 }          // the executable path
        while i < size && buf[i] == 0 { i += 1 }          // padding
        var out: [String] = []
        while out.count < argc && i < size {
            var j = i
            while j < size && buf[j] != 0 { j += 1 }
            out.append(String(decoding: buf[i..<j], as: UTF8.self))
            i = j + 1
        }
        return out
    }
}

/// Peer pid of a connected unix socket (LOCAL_PEERPID).
func socketPeerPid(of fd: Int32) -> Int32? {
    var pid: pid_t = 0
    var len = socklen_t(MemoryLayout<pid_t>.size)
    guard getsockopt(fd, 0 /* SOL_LOCAL */, 0x002 /* LOCAL_PEERPID */, &pid, &len) == 0, pid > 0 else { return nil }
    return pid
}

// MARK: - Facts about a pane root, for the approval panel

struct PaneFacts: Equatable {
    /// The pane root's full command line (argv only), or its path when argv could not be read.
    let command: String
    let cwd: String
    let rootPath: String
    let rootArgs: [String]

    init(command: String, cwd: String, rootPath: String? = nil, rootArgs: [String] = []) {
        self.command = command
        self.cwd = cwd
        self.rootPath = rootPath ?? command
        self.rootArgs = rootArgs
    }
}

enum PaneFactsReader {
    static func read(rootPid: Int32, rootPath: String?, table: ProcessTable) -> PaneFacts {
        var vpi = proc_vnodepathinfo()
        let size = Int32(MemoryLayout<proc_vnodepathinfo>.size)
        var cwd = "?"
        if proc_pidinfo(rootPid, PROC_PIDVNODEPATHINFO, 0, &vpi, size) == size {
            cwd = withUnsafeBytes(of: &vpi.pvi_cdir.vip_path) { raw -> String in
                guard let base = raw.baseAddress?.assumingMemoryBound(to: CChar.self) else { return "?" }
                return String(cString: base)
            }
            if cwd.isEmpty { cwd = "?" }
        }
        let path = rootPath ?? "?"
        let argv = table.args(rootPid) ?? []
        return PaneFacts(command: argv.isEmpty ? path : argv.joined(separator: " "), cwd: cwd, rootPath: path, rootArgs: argv)
    }
}
