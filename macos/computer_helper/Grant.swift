import Foundation

// "Hand it over" (experimental): a standing grant. In the session window the person can also tick that later requests of
// the same AI program in the same tab, for the same apps, start without the window until a time they choose, and which kinds
// of important step (send, delete, publish) then run without asking. Only the person's own click in that window makes one
// (the same gate as Allow); it lives in the helper's memory only and ends with the stop key, the banner's Stop, a screen
// lock, sleep, its time, or the helper or ShellBot ending. No file, setting or argument makes or lengthens one. The one file
// it reads is the list of internal sites the window shows; the list shown is the list kept, a later change of the file
// counts for no grant already made.

/// The kinds of important step a grant can cover. Anything else that asks (pay, order, grant access, make a key, a password,
/// a terminal or AI app, a step whose target cannot be read, an app the session did not name, a step the AI marked ...) can
/// never be covered.
enum GrantKind: String, CaseIterable, Comparable {
    case send, delete, publish

    static func < (a: GrantKind, b: GrantKind) -> Bool { allCases.firstIndex(of: a)! < allCases.firstIndex(of: b)! }
}

/// What the person chose in the window's hand-over part.
struct GrantChoice: Equatable {
    var hours: Int
    var kinds: Set<GrantKind>
    /// "Listed internal sites" ticked: in a browser the kinds count on those sites only. Unticked: never in a browser.
    var sites: Bool
}

/// The program the grant was given to: the AI program found in the tab and the program that connected to the helper (the
/// AI's ShellBot tool server), each by pid and start time. A script the AI starts in the same tab connects as another
/// program, so it gets no grant; a restarted AI or tool server asks again.
struct CallerBinding: Equatable {
    let peerPid: Int32
    let peerStart: Int64
    let aiPid: Int32
    let aiStart: Int64
}

/// A site of the internal list: a full host name (https, port 443) and paths under it that do not count (pages people upload).
struct SiteRule: Equatable {
    let host: String
    let excluded: [String]

    var shown: String { host + excluded.map { " (− \($0))" }.joined() }
}

/// What a grant did, for the summary at its end. Counts and bundle ids only, never what was typed or where.
struct GrantStats: Equatable {
    var sessions = 0
    var steps = 0
    var asked = 0
    var refused = 0
    /// app bundle id → steps done there
    var apps: [String: Int] = [:]
    /// kind → app → steps of that kind done without asking because the grant covered them
    var covered: [GrantKind: [String: Int]] = [:]
}

struct Grant {
    let id: String
    let pane: PaneIdentity
    let tmuxSession: String?
    let ai: AIKind
    let binding: CallerBinding
    let apps: [String]
    let kinds: Set<GrantKind>
    /// The sites the window listed, kept when Allow was clicked; empty when the box was not ticked.
    let sites: [SiteRule]
    let createdAt: TimeInterval
    let endsAt: TimeInterval
    var stats = GrantStats()
    /// The window's background box was shown and ticked: only then may the grant's sessions be background ones.
    var background = false
}

/// How one step of a grant's session went, for its count.
enum GrantStep: Equatable {
    case done(app: String, covered: Set<GrantKind>)
    case asked(app: String)
    case refused(app: String)
}

/// What the helper keeps on disk about grants, so that none ends without its summary and its grant_end line: the running
/// ones (counts and bundle ids, written as they change) and the summaries the person has not closed yet. Never a source of a
/// grant: nothing is restored from it, a leftover running entry only becomes a summary ("helper_ended"). Any program of the
/// person could write the files, so every field is checked and an entry that fails is dropped.
enum GrantJournal {
    static let maxEntries = 8
    static let maxBytes = 64 * 1024

    static func read(_ path: String) -> [GrantSummary] {
        guard let a = try? FileManager.default.attributesOfItem(atPath: path), (a[.type] as? FileAttributeType) == .typeRegular,
              let size = a[.size] as? Int, size <= maxBytes, let data = FileManager.default.contents(atPath: path),
              let list = (try? JSONSerialization.jsonObject(with: data)) as? [[String: Any]] else { return [] }
        var out: [GrantSummary] = []
        for d in list.prefix(maxEntries) { if let s = GrantSummary(journal: d), !out.contains(where: { $0.id == s.id }) { out.append(s) } }
        return out
    }

    static func data(_ list: [GrantSummary]) -> Data {
        (try? JSONSerialization.data(withJSONObject: list.suffix(maxEntries).map { $0.json }, options: [.sortedKeys])) ?? Data()
    }

    /// Replaces the file at once (an empty list removes it); only the person may read it.
    static func write(_ list: [GrantSummary], to path: String) {
        if list.isEmpty { try? FileManager.default.removeItem(atPath: path); return }
        try? data(list).write(to: URL(fileURLWithPath: path), options: .atomic)
        chmod(path, 0o600)
    }
}

/// The end of a grant, as the log, the summary window and the tab's next `status` give it.
struct GrantSummary: Equatable {
    let id: String
    let pane: PaneIdentity
    let reason: String
    let minutes: Int
    let kinds: Set<GrantKind>
    let stats: GrantStats

    /// The same summary, ended for another reason (a running entry left by a helper that ended).
    func ending(_ why: String) -> GrantSummary { GrantSummary(id: id, pane: pane, reason: why, minutes: minutes, kinds: kinds, stats: stats) }


    var json: [String: Any] {
        var covered: [String: Any] = [:]
        for (k, apps) in stats.covered { covered[k.rawValue] = apps }
        return ["id": id, "ended": reason, "minutes": minutes, "sessions": stats.sessions, "steps": stats.steps,
                "asked": stats.asked, "refused": stats.refused, "apps": stats.apps, "covered": covered,
                "kinds": kinds.sorted().map { $0.rawValue }]
    }

    /// One line for the audit log: counts and bundle ids only.
    var logText: String {
        let apps = stats.apps.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: ",")
        let covered = GrantKind.allCases.compactMap { k -> String? in
            guard let a = stats.covered[k], !a.isEmpty else { return nil }
            return "\(k.rawValue):" + a.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "+")
        }.joined(separator: ";")
        return "\(reason):minutes=\(minutes),steps=\(stats.steps),asked=\(stats.asked),refused=\(stats.refused),"
            + "sessions=\(stats.sessions),apps=[\(apps)],covered=[\(covered)]"
    }
}

enum GrantRules {
    static let hours = [1, 2, 4, 8]
    static let defaultHours = 1
    /// A session a grant starts lasts this long at most (never past the grant's end); the AI asks again after it.
    static let sessionMinutes = 60
    static let maxSites = 30
    static let sitesFile = "internal-sites.txt"

    /// The window offers a grant only for a verified AI that asked for a live session and named its apps, none of them a
    /// terminal or AI app, a finance app or a blocked one, and only when the helper could tell which programs asked.
    /// "The whole computer" cannot be handed over.
    static func offered(liveAsked: Bool, verified: Bool, apps: [String], bound: Bool) -> Bool {
        guard liveAsked, verified, bound, !apps.isEmpty else { return false }
        return !apps.contains { id in
            LiveRules.isBlocked(bundleID: id) || [.powerTool, .finance].contains(LiveRules.category(bundleID: id))
        }
    }

    /// A later request is covered: the same tab (the helper's own lookup), tmux session, AI kind, AI program and connecting
    /// program, a live request, apps that are all in the grant, and the grant still running.
    static func covers(_ g: Grant, pane: PaneIdentity, tmuxSession: String?, ai: AIKind, verified: Bool, binding: CallerBinding?,
                       live: Bool, apps: [String], background: Bool = false, at t: TimeInterval) -> Bool {
        guard t < g.endsAt, g.pane == pane, verified, live, ai == g.ai, binding == g.binding, !apps.isEmpty else { return false }
        // the mode the window gave: a grant made for the background never starts a session with the pointer and the whole
        // screen, and one made without it is not silently turned into background either; either way the window asks
        if background != g.background { return false }
        if g.tmuxSession != tmuxSession { return false }
        let granted = Set(g.apps.map { $0.lowercased() })
        return apps.allSatisfy { granted.contains($0.lowercased()) }
    }

    /// The step runs without asking: it asked for reasons only, each covered by a ticked kind; and in a browser (at either end
    /// of a drag) only on a listed site (`siteListed`, read for that step).
    static func lets(_ reasons: Set<AskReason>, kinds: Set<GrantKind>, inBrowser: Bool, siteListed: Bool) -> Bool {
        guard !reasons.isEmpty, reasons.allSatisfy({ $0.covered(by: kinds) }) else { return false }
        return !inBrowser || siteListed
    }

    /// Typed text that goes on after a line break (another break counts; "\r\n" is one): the Return may already have sent,
    /// opened or run something, and what follows lands where nothing was read. While a grant is in play it asks, and no kind
    /// covers it. Text with one break at its very end (a line, then Return) is judged by the other rules as before.
    static func textAfterBreak(_ text: String?) -> Bool {
        guard let t = text, let i = t.firstIndex(where: { $0 == "\n" || $0 == "\r" || $0 == "\r\n" }) else { return false }
        return t.index(after: i) < t.endIndex
    }

    /// The kinds a set of reasons used: what the grant covered on a step that ran because of it.
    static func kinds(_ reasons: Set<AskReason>) -> Set<GrantKind> {
        Set(reasons.flatMap { $0.needs ?? [] })
    }

    // MARK: the internal sites

    /// One host per line, full name, no wildcard: `host.example.com`, optionally `https://` before it and `/` after it. Paths
    /// that do not count follow on the same line, each starting with `!/`. `#` starts a comment. A line that is not such a
    /// host (a wildcard, another scheme, a port, a path, a user) is ignored and returned apart, so the window can say so.
    static func parseSites(_ text: String) -> (sites: [SiteRule], ignored: [String]) {
        var sites: [SiteRule] = []
        var ignored: [String] = []
        for raw in text.split(whereSeparator: { $0 == "\n" || $0 == "\r" }) {
            let line = String(raw.split(separator: "#", maxSplits: 1, omittingEmptySubsequences: false).first ?? "")
                .trimmingCharacters(in: .whitespaces)
            if line.isEmpty { continue }
            let parts = line.split(separator: " ").map(String.init)
            var host = parts[0].lowercased()
            if host.hasPrefix("https://") { host.removeFirst("https://".count) }
            if host.hasSuffix("/") { host.removeLast() }
            let excluded = parts.dropFirst().compactMap { p -> String? in
                guard p.hasPrefix("!/"), !p.contains(";"), !p.contains("\\") else { return nil }
                // a plain prefix unless it ends in "/": "!/api/screenshot" also keeps out /api/screenshot-service/
                let n = normalPath(String(p.dropFirst()))
                return p.hasSuffix("/") || n == "/" ? n : String(n.dropLast())
            }
            guard isHostName(host), excluded.count == parts.count - 1, sites.count < maxSites,
                  !sites.contains(where: { $0.host == host }) else {
                ignored.append(String(line.prefix(80)))
                continue
            }
            sites.append(SiteRule(host: host, excluded: excluded))
        }
        return (sites, ignored)
    }

    /// Letters, digits, dots and hyphens; at least one dot; no empty label; no wildcard, port, path or user.
    static func isHostName(_ h: String) -> Bool {
        guard h.count <= 253, h.contains("."), !h.hasPrefix("."), !h.hasSuffix("."), !h.contains("..") else { return false }
        return h.unicodeScalars.allSatisfy { ("a"..."z").contains($0) || ("0"..."9").contains($0) || $0 == "." || $0 == "-" }
            && !h.split(separator: ".").contains { $0.hasPrefix("-") || $0.hasSuffix("-") }
    }

    /// `normalPath`, or nil when the path holds ";" or "\\" at any stage of decoding or an escape that does not decode.
    static func strictPath(_ p: String) -> String? {
        var cur = p
        for _ in 0..<4 {
            if cur.contains(";") || cur.contains("\\") { return nil }
            // a control character (%00, a line break, DEL ...), as written or decoded: never compared
            if cur.unicodeScalars.contains(where: { $0.value < 0x20 || (0x7F...0x9F).contains($0.value) }) { return nil }
            guard cur.contains("%") else { return normalPath(cur) }
            guard let next = cur.removingPercentEncoding else { return nil }
            cur = next
        }
        return nil   // still escaped after four rounds: not compared
    }

    /// A path as a page sees it: escapes decoded, `//` folded, `.` and `..` resolved, lowercase, ending in `/`.
    static func normalPath(_ p: String) -> String {
        var decoded = p
        for _ in 0..<3 { decoded = decoded.removingPercentEncoding ?? decoded }
        var out: [Substring] = []
        for seg in decoded.lowercased().split(separator: "/", omittingEmptySubsequences: true) {
            if seg == "." { continue }
            if seg == ".." { _ = out.popLast(); continue }
            out.append(seg)
        }
        return "/" + out.joined(separator: "/") + (out.isEmpty ? "" : "/")
    }

    /// Every page around the target (the innermost first, frames included) is on the list: https, the host exactly, the
    /// default port, no user, not under an excluded path. Nothing read, an empty list, about:, blob:, data: or anything that
    /// does not parse: not listed.
    static func siteListed(_ pages: [String]?, sites: [SiteRule]) -> Bool {
        guard let pages = pages, !pages.isEmpty, !sites.isEmpty else { return false }
        return pages.allSatisfy { page in
            guard let c = URLComponents(string: page), c.scheme?.lowercased() == "https", c.user == nil, c.password == nil,
                  c.port == nil || c.port == 443, var host = c.host?.lowercased(), !host.isEmpty else { return false }
            if host.hasSuffix(".") { host.removeLast() }
            guard let rule = sites.first(where: { $0.host == host }) else { return false }
            // ";" (path parameters) or "\\" in the path, as written or decoded, could slip past an excluded path on some
            // servers; an escape that does not decode cannot be compared: not listed
            guard let path = strictPath(c.percentEncodedPath) else { return false }
            return !rule.excluded.contains { path.hasPrefix($0) }
        }
    }

    // MARK: words

    static let sendWords = ["send", "submit", "送出", "寄出", "傳送", "發送", "发送", "送信"]
    static let deleteWords = ["delete", "remove", "刪除", "移除", "删除", "削除"]
    /// Closing that a grant may cover as "delete": a tab, a window, a document; moving to the Trash.
    static let closeWords = ["close", "move to trash", "move to bin", "關閉", "关闭", "閉じる", "移到垃圾桶", "丟到垃圾桶", "ゴミ箱に入れる"]
    static let publishWords = ["publish", "發布", "發佈", "发布", "公開"]
    /// Deletes that cannot be undone and closing that is no plain close (quit, log out, erase, empty, reset ...): never covered.
    static let permanentWords = ["permanently", "delete forever", "delete account", "delete my account", "empty trash", "empty bin",
                                 "永久刪除", "永久删除", "清空垃圾桶", "清空廢紙簍", "清空废纸篓", "清空回收站", "刪除帳號", "刪除帳戶",
                                 "删除账号", "删除帐户", "删除账户", "完全に削除", "ゴミ箱を空", "アカウントを削除", "アカウント削除"]

    // An account, a subscription or a repository that ends is CommitRules.accountWords (Policy.swift, the same list the
    // free run asks on): LiveAsk's titleReasons marks it permanent, so no grant covers it, like deleting an account.

    static func has(_ title: String?, _ list: [String]) -> Bool {
        guard let t = title?.lowercased(), !t.isEmpty else { return false }
        return list.contains { t.contains($0) }
    }

    /// Every important word that is not a send or delete word (pay, buy, order, subscribe, transfer, top up ...): never
    /// covered. Worked out from the list itself, so a word added there later is never covered until it is put in one of
    /// the lists above.
    static var moneyWords: [String] { CommitRules.words.filter { !sendWords.contains($0) && !deleteWords.contains($0) } }
}

/// Why a step asks while steps are not asked one by one. BrokerLive collects every reason of a step (LiveRules.stepReasons
/// plus what it read); the step asks when any is left that the grant does not cover. A reason the switch below does not
/// name cannot be added: there is no default, so the compiler stops a new reason that forgot to say what covers it.
enum AskReason: Hashable {
    // from the target's names, the keys and the app's kind
    case powerTool, sendTitle, deleteTitle, publishTitle, sharesTitle, closeTitle, moneyTitle, mixedTitle, closingOther,
         permanent, grantTitle, makesKey, devTools, paste, sendKey, deleteKey, closeKey, quitKey, otherKey, mailSend
    // from what BrokerLive read about the step
    case aiMarked, unverified, closeButton, trashDrop, unread, webSend, formEnter, password, scriptURL, secret, consent,
         outside, browserUnmeasured, cannotRead, textAfterBreak

    /// The kinds a grant must hold to cover it; nil: no grant covers it.
    var needs: Set<GrantKind>? {
        switch self {
        case .sendTitle, .sendKey, .mailSend, .webSend, .formEnter: return [.send]
        case .deleteTitle, .closeTitle, .deleteKey, .closeKey, .quitKey, .closeButton, .trashDrop: return [.delete]
        case .publishTitle, .sharesTitle: return [.publish]
        case .powerTool, .moneyTitle, .mixedTitle, .closingOther, .permanent, .grantTitle, .makesKey, .devTools, .paste,
             .otherKey, .aiMarked, .unverified, .unread, .password, .scriptURL, .secret, .consent, .outside,
             .browserUnmeasured, .cannotRead, .textAfterBreak:
            return nil
        }
    }

    func covered(by kinds: Set<GrantKind>) -> Bool { needs.map { $0.isSubset(of: kinds) } ?? false }
}

extension GrantSummary {
    /// An entry of GrantJournal, checked field by field: the id the helper makes, an end it knows, sane counts, known kinds,
    /// bundle ids. The pane is not kept (the summary does not need it).
    init?(journal d: [String: Any]) {
        func count(_ v: Any?) -> Int? { (v as? NSNumber).map { $0.intValue }.flatMap { (0...1_000_000).contains($0) ? $0 : nil } }
        func apps(_ v: Any?) -> [String: Int]? {
            guard let m = v as? [String: Any], m.count <= 40 else { return nil }
            var out: [String: Int] = [:]
            for (k, n) in m {
                guard k.range(of: Broker.bundleIDPattern, options: .regularExpression) != nil, let c = count(n) else { return nil }
                out[k] = c
            }
            return out
        }
        guard let id = d["id"] as? String, id.range(of: "^g-[0-9a-f]{16}$", options: .regularExpression) != nil,
              let ended = d["ended"] as? String, GrantSummary.ends.contains(ended),
              let minutes = count(d["minutes"]), minutes <= 24 * 60,
              let sessions = count(d["sessions"]), let steps = count(d["steps"]), let asked = count(d["asked"]),
              let refused = count(d["refused"]), let appCounts = apps(d["apps"]),
              let kindNames = d["kinds"] as? [String], kindNames.count <= GrantKind.allCases.count,
              let coveredIn = d["covered"] as? [String: Any], coveredIn.count <= GrantKind.allCases.count else { return nil }
        var kinds: Set<GrantKind> = []
        for k in kindNames { guard let g = GrantKind(rawValue: k) else { return nil }; kinds.insert(g) }
        var covered: [GrantKind: [String: Int]] = [:]
        for (k, v) in coveredIn { guard let g = GrantKind(rawValue: k), let m = apps(v) else { return nil }; covered[g] = m }
        var stats = GrantStats()
        stats.sessions = sessions; stats.steps = steps; stats.asked = asked; stats.refused = refused
        stats.apps = appCounts; stats.covered = covered
        self.init(id: id, pane: PaneIdentity(serverPid: 0, rootPid: 0, rootStart: 0), reason: ended, minutes: minutes, kinds: kinds, stats: stats)
    }

    /// The ends a journal entry may say: the window's reasons, and "running" for a grant that had not ended when it was written.
    static var ends: Set<String> { Set(GrantStrings.en.reasons.keys).union(["running"]) }
}
