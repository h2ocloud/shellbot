import Foundation

// Everything under Paths.base. Shared by the production and the test build.
extension Paths {
    static var socket: String { base + "/helper.sock" }
    static var lock: String { base + "/helper.lock" }
    static var logDir: String { base + "/log" }
    /// Browsers the helper opened for reading (LiveWeb.swift), so a crash does not leave them so.
    static var pageNames: String { base + "/page-names" }
    /// The input source that was on before the helper switched to plain keys for one piece of text (LiveTyping.swift).
    static var inputSource: String { base + "/input-source" }
    /// Grants running now and the summaries the person has not closed (GrantJournal): no grant ends without its summary.
    static var grantsRunning: String { base + "/grants-running.json" }
    static var grantSummaries: String { base + "/grant-summaries.json" }

    /// Creates the base folder and the log folder with mode 0700 (and fixes the mode of existing ones).
    static func prepare() -> Bool {
        for dir in [base, logDir] {
            if !makeDirs(dir) { return false }
            chmod(dir, 0o700)
        }
        return true
    }

    static func makeDirs(_ path: String) -> Bool {
        var current = ""
        for part in path.split(separator: "/") {
            current += "/" + part
            if mkdir(current, 0o700) != 0 && errno != EEXIST { return false }
        }
        return true
    }
}
