import Foundation
import CryptoKit
import os

// Audit log: one JSONL file per day, mode 0600, every line carries the SHA-256 of the line before it.
// It never holds typed text or a picture: who asked what, what was decided, and for a live step the app, the kind of
// control and its name (cut to AuditTarget.titleLimit), so the person can see afterwards what was pressed.

enum ChainCheck {
    static let genesis = String(repeating: "0", count: 64)

    static func hash(_ line: String) -> String {
        SHA256.hash(data: Data(line.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Returns the index of the first line whose `prev` does not match the line before it, or nil if the chain holds.
    /// A line that is not valid JSON counts as broken.
    static func firstBreak(lines: [String]) -> Int? {
        var expected: String?
        for (i, line) in lines.enumerated() {
            guard let data = line.data(using: .utf8),
                  let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
                  let prev = obj["prev"] as? String else { return i }
            if let e = expected, prev != e { return i }
            expected = hash(line)
        }
        return nil
    }
}

final class AuditLog {
    private let dir: String
    private let lock = NSLock()
    private let now: () -> Date
    private var lastHash: String
    private let osLog = Logger(subsystem: "com.h2ocloud.shellframe.computer", category: "audit")

    init(dir: String, now: @escaping () -> Date = Date.init) {
        self.dir = dir
        self.now = now
        self.lastHash = ChainCheck.genesis
        self.lastHash = AuditLog.headFromDisk(dir: dir)
    }

    private static func dayName(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: d)
    }

    private static func isoTime(_ d: Date) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f.string(from: d)
    }

    /// Hash of the last line of the newest log file, so a new day (or a restart) continues the chain.
    private static func headFromDisk(dir: String) -> String {
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [])
            .filter { $0.hasSuffix(".jsonl") }.sorted()
        for name in names.reversed() {
            guard let text = try? String(contentsOfFile: dir + "/" + name, encoding: .utf8) else { continue }
            if let last = text.split(separator: "\n", omittingEmptySubsequences: true).last {
                return ChainCheck.hash(String(last))
            }
        }
        return ChainCheck.genesis
    }

    var chainHead: String {
        lock.lock(); defer { lock.unlock() }
        return lastHash
    }

    /// Appends one line. Nothing given to it may contain typed text; a control's name goes to the file only, not to os_log.
    func record(caller: CallerInfo?, tool: String, tier: String?, decision: String,
                session: String?, approval: String?, apps: [String], tmux: String? = nil, target: AuditTarget? = nil) {
        lock.lock(); defer { lock.unlock() }
        let date = now()
        let obj: [String: Any] = [
            "time": AuditLog.isoTime(date),
            "caller": caller?.kind.rawValue ?? NSNull(),
            "ai": caller?.ai.rawValue ?? NSNull(),
            "pane": caller?.pane.map { $0.description } ?? NSNull(),
            "tool": tool,
            "tier": tier ?? NSNull(),
            "decision": decision,
            "session": session ?? NSNull(),
            "approval": approval ?? NSNull(),
            "app": apps.isEmpty ? (target?.app ?? NSNull()) : apps.joined(separator: ","),
            "role": target?.role ?? NSNull(),
            "title": target?.title ?? NSNull(),
            "tmux": tmux.map { String($0.prefix(12)) } ?? NSNull(),
            "prev": lastHash,
        ]
        guard let data = try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys, .withoutEscapingSlashes]),
              let line = String(data: data, encoding: .utf8) else { return }
        let path = dir + "/" + AuditLog.dayName(date) + ".jsonl"
        let fd = open(path, O_WRONLY | O_CREAT | O_APPEND, 0o600)
        if fd >= 0 {
            fchmod(fd, 0o600)
            let bytes = Array((line + "\n").utf8)
            _ = bytes.withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
            close(fd)
        }
        lastHash = ChainCheck.hash(line)
        osLog.info("""
        time=\(AuditLog.isoTime(date), privacy: .public) caller=\(caller?.kind.rawValue ?? "-", privacy: .public) \
        ai=\(caller?.ai.rawValue ?? "-", privacy: .public) pane=\(caller?.pane?.description ?? "-", privacy: .public) \
        tool=\(tool, privacy: .public) tier=\(tier ?? "-", privacy: .public) decision=\(decision, privacy: .public) \
        session=\(session ?? "-", privacy: .public) approval=\(approval ?? "-", privacy: .public) \
        app=\(apps.joined(separator: ","), privacy: .public) tmux=\(tmux.map { String($0.prefix(12)) } ?? "-", privacy: .public)
        """)
    }

    /// Called at start and once a day: the current chain head goes to os_log, outside the file.
    func logChainHead() {
        let head = chainHead
        osLog.info("chain_head=\(head, privacy: .public)")
    }
}
