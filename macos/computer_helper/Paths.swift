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

    /// Code-signing identifier of the ShellBot app. A tab's tmux client must be filed under a process that carries it.
    static let shellbotCodeIdentifier = "com.h2ocloud.shellframe"
}
