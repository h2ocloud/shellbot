import Foundation
import Darwin

/// Splits a byte stream into newline-delimited lines of at most `maxLine` bytes.
struct LineFramer {
    static let maxLine = 64 * 1024

    enum Event: Equatable {
        case line(Data)
        case tooLong
    }

    private var buffer = Data()

    /// Feed bytes; get back every complete line, or `.tooLong` (and stop) the moment a line passes the limit.
    mutating func feed(_ bytes: Data) -> [Event] {
        buffer.append(bytes)
        var events: [Event] = []
        while true {
            if let nl = buffer.firstIndex(of: 0x0A) {
                let length = buffer.distance(from: buffer.startIndex, to: nl)
                if length > LineFramer.maxLine {
                    buffer.removeAll()
                    events.append(.tooLong)
                    return events
                }
                let line = buffer.subdata(in: buffer.startIndex..<nl)
                buffer.removeSubrange(buffer.startIndex...nl)
                if !line.isEmpty { events.append(.line(line)) }
            } else {
                if buffer.count > LineFramer.maxLine {
                    buffer.removeAll()
                    events.append(.tooLong)
                }
                return events
            }
        }
    }
}

/// A unix socket server for newline-delimited JSON. The caller is identified again on every request.
final class SocketServer {
    static let maxConnections = 32
    static let idleSeconds: Int32 = 300

    private let path: String
    private let broker: Broker
    private let table: ProcessTable
    private var listenFd: Int32 = -1
    private let countLock = NSLock()
    private var connections = 0

    init(path: String, broker: Broker, table: ProcessTable) {
        self.path = path
        self.broker = broker
        self.table = table
    }

    var connectionCount: Int {
        countLock.lock(); defer { countLock.unlock() }
        return connections
    }

    func start() -> Bool {
        var addr = sockaddr_un()
        addr.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8CString)
        let capacity = MemoryLayout.size(ofValue: addr.sun_path)
        guard bytes.count <= capacity else { return false }
        withUnsafeMutableBytes(of: &addr.sun_path) { raw in
            for (i, b) in bytes.enumerated() { raw[i] = UInt8(bitPattern: b) }
        }
        unlink(path)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        let oldMask = umask(0o077)
        let len = socklen_t(MemoryLayout<sockaddr_un>.size)
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, len) }
        }
        umask(oldMask)
        guard bound == 0 else { close(fd); return false }
        chmod(path, 0o600)
        guard listen(fd, 8) == 0 else { close(fd); return false }
        listenFd = fd
        let thread = Thread { [weak self] in self?.acceptLoop() }
        thread.name = "accept"
        thread.start()
        return true
    }

    func stop() {
        if listenFd >= 0 { close(listenFd); listenFd = -1 }
        unlink(path)
    }

    private func acceptLoop() {
        while listenFd >= 0 {
            let c = accept(listenFd, nil, nil)
            if c < 0 {
                if errno == EINTR { continue }
                return
            }
            var one: Int32 = 1
            setsockopt(c, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
            var uid: uid_t = 0
            var gid: gid_t = 0
            guard getpeereid(c, &uid, &gid) == 0, uid == getuid() else { close(c); continue }
            countLock.lock()
            let accepted = connections < SocketServer.maxConnections
            if accepted { connections += 1 }
            countLock.unlock()
            if !accepted { close(c); continue }
            let thread = Thread { [weak self] in
                self?.serve(c)
                self?.countLock.lock()
                self?.connections -= 1
                self?.countLock.unlock()
            }
            thread.name = "conn"
            thread.start()
        }
    }

    private func serve(_ fd: Int32) {
        defer { close(fd) }
        var framer = LineFramer()
        var buf = [UInt8](repeating: 0, count: 4096)
        while true {
            var pfd = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
            let r = poll(&pfd, 1, SocketServer.idleSeconds * 1000)
            if r < 0 && errno == EINTR { continue }
            if r <= 0 { return }
            let n = read(fd, &buf, buf.count)
            if n <= 0 { return }
            for event in framer.feed(Data(buf[0..<n])) {
                switch event {
                case .tooLong:
                    _ = send(fd, Reply.fail(nil, "line_too_long", "A request line may be at most 64 KiB.").data())
                    return
                case .line(let line):
                    // Identify the caller on every request, not only on connect.
                    guard let pid = socketPeerPid(of: fd) else {
                        _ = send(fd, Reply.fail(nil, "no_peer", "Could not identify the caller.").data())
                        return
                    }
                    let caller = CallerIdentifier.identify(peerPid: pid, table: table)
                    if !send(fd, broker.handle(line: line, caller: caller).data()) { return }
                }
            }
        }
    }

    @discardableResult
    private func send(_ fd: Int32, _ data: Data) -> Bool {
        var sent = 0
        let bytes = [UInt8](data)
        while sent < bytes.count {
            let n = bytes.withUnsafeBufferPointer { write(fd, $0.baseAddress! + sent, bytes.count - sent) }
            if n < 0 { if errno == EINTR { continue }; return false }
            sent += n
        }
        return true
    }
}
