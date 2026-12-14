import Foundation

// Production base folder. The home folder comes from the account database, never from $HOME,
// so an environment variable cannot move the socket, the lock or the log.
// A test build replaces this file with a generated TestPaths.swift.
enum Paths {
    static let base: String = {
        if let pw = getpwuid(getuid()), let dir = pw.pointee.pw_dir {
            return String(cString: dir) + "/.config/shellframe/computer-use"
        }
        return "/var/empty/.config/shellframe/computer-use"
    }()

    /// The one tmux socket that counts as a ShellBot tab: the per-user default socket. A tmux server
    /// on any other socket (`tmux -L name`, `-S path`) is not a tab, whoever started it.
    static let tmuxSocket: String = "/private/tmp/tmux-\(getuid())/default"

    /// What the ShellBot launcher must satisfy, as a code requirement (not a string compare), checked
    /// with a strict dynamic check on the running process. A Team ID can be added here later.
    static let shellbotRequirement = #"identifier "com.h2ocloud.shellframe""#

    /// Folders the trusted tmux client may live in (after realpath). Package-manager install folders only.
    static let tmuxDirs = ["/opt/homebrew/Cellar/tmux/", "/usr/local/Cellar/tmux/", "/opt/local/bin/"]
}
