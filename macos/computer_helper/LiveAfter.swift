import Foundation

// Live mode, the pure rules of three small things (all unit-tested in SelfTestLive.swift):
//   * Settle: after an action, when has the screen stopped moving, so the action's reply can carry the picture of its result;
//   * the baseline mac_watch compares against;
//   * the ShellBot voice-mode listening bar (the separate sf-speech program), told apart by its executable path, and the
//     banner's "the AI is waiting" phrase.
// Nothing here touches the machine except `SpeechBar.running`, which reads the process table.

/// When the screen has settled after an action. Frames are sampled as fast as a capture takes (the backend asks for them), and
/// only frames whose capture began after the action ended count: a capture already in flight then shows the old screen.
enum Settle {
    /// No newer change for this long after the last one: the screen has settled.
    static let quiet: TimeInterval = 0.25
    /// Never wait longer than this after the action.
    static let maxWait: TimeInterval = 1.0
    /// Nothing changed at all in this time: the action changed nothing visible, the latest frame is the answer.
    static let noChange: TimeInterval = 0.6

    /// One frame captured after the action. `at` is when the capture finished; `moved` says it differs from the frame before it
    /// (the first one: from the frame the action started from).
    struct Sample: Equatable {
        let at: TimeInterval
        let moved: Bool
    }

    enum Verdict: Equatable {
        case wait
        case use(Int)       // the index of the sample to use
        case giveUp         // no frame came in time: the caller uses the latest it has
    }

    static func verdict(actionAt: TimeInterval, now: TimeInterval, samples: [Sample]) -> Verdict {
        let sinceAction = now - actionAt
        guard let last = samples.indices.last else { return sinceAction >= maxWait ? .giveUp : .wait }
        if sinceAction >= maxWait { return .use(last) }
        if let lastMoved = samples.lastIndex(where: { $0.moved }) {
            // Settled: at least one frame after the last change that did not move, and the last change is `quiet` old.
            if lastMoved < last && now - samples[lastMoved].at >= quiet { return .use(last) }
            return .wait
        }
        return sinceAction >= noChange ? .use(last) : .wait
    }

    /// Whether two thumbnails differ at all: one cell moved by more than 12 grey levels. Much finer than `LiveRules.changed`
    /// (which asks for 1.5% of the cells): here a small change must still count as "something happened".
    static func moved(_ a: [UInt8]?, _ b: [UInt8]?) -> Bool {
        guard let a = a, let b = b, a.count == b.count, !a.isEmpty else { return true }
        for i in 0..<a.count where abs(Int(a[i]) - Int(b[i])) > 12 { return true }
        return false
    }
}

extension LiveRules {
    /// What `watch` compares against: the frame at the end of the pane's last action when that is newer than its last look
    /// (the screen may have reacted already, before the AI called watch), else the last look, else the latest frame.
    /// `actionSeq` / `lookSeq` are frame sequence numbers (one counter for both, so they order).
    static func watchBaseline(lookSeq: Int?, lookThumb: [UInt8]?, actionSeq: Int?, actionThumb: [UInt8]?,
                              latest: [UInt8]?) -> [UInt8]? {
        if let a = actionSeq, let t = actionThumb, a > (lookSeq ?? -1) { return t }
        if let t = lookThumb { return t }
        return latest
    }
}

/// ShellBot's voice-mode listening bar is drawn by the separate program sf-speech (a 600x58 floating panel at the bottom of the
/// screen that shows the words while the person speaks). It is not the AI's business and its words change all the time, so its
/// windows are left out of the capture, like the helper's own. The process is identified by its executable path from the
/// kernel (proc_pidpath), never by a name the process chose.
enum SpeechBar {
    /// `<home>/.local/share/shellframe/speech/sf-speech-` : what the program's file name starts with (apple_speech.built_path).
    static func prefix(home: String) -> String { home + "/.local/share/shellframe/speech/sf-speech-" }

    /// The path is exactly the prefix plus the build tag (12 lowercase hex digits, a hash of the source): no other folder,
    /// no deeper path, no longer or shorter tag, no look-alike name.
    static func matches(path: String, home: String) -> Bool {
        let p = prefix(home: home)
        guard !home.isEmpty, home.hasPrefix("/"), path.hasPrefix(p) else { return false }
        let tag = path.dropFirst(p.count)
        return tag.count == 12 && tag.allSatisfy { $0.isASCII && ($0.isNumber || ("a"..."f").contains($0)) }
    }

    /// The account's home folder from the account database, never from $HOME (the same rule as Paths.swift).
    static let home: String = {
        if let pw = getpwuid(getuid()), let dir = pw.pointee.pw_dir { return String(cString: dir) }
        return ""
    }()

    static func isBar(pid: Int32) -> Bool {
        var buf = [CChar](repeating: 0, count: 4096)
        guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return false }
        return matches(path: String(cString: buf), home: home)
    }

    /// Every running sf-speech of this account (the process table, by path).
    static func running() -> [Int32] {
        let n = proc_listallpids(nil, 0)
        guard n > 0 else { return [] }
        var pids = [Int32](repeating: 0, count: Int(n) + 64)
        let got = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<Int32>.stride))
        guard got > 0 else { return [] }
        return pids.prefix(Int(got)).filter { $0 > 0 && isBar(pid: $0) }
    }
}

/// What the red banner says, persistently, while the AI has stopped and the person's next sentence is awaited (voice mode).
/// Fixed phrases; the minutes come from the helper's own session expiry, never from the caller.
enum WaitingNote {
    /// Whole minutes left, rounded up, at least 1.
    static func minutes(secondsLeft: TimeInterval) -> Int { max(1, Int((max(0, secondsLeft) / 60).rounded(.up))) }

    static func phrase(zh: Bool, secondsLeft: TimeInterval) -> String {
        let n = minutes(secondsLeft: secondsLeft)
        return zh ? "AI 停下來了，等你下一句 · 操作還剩 \(n) 分鐘"
                  : "The AI has stopped and is waiting for you · \(n) min left"
    }
}
