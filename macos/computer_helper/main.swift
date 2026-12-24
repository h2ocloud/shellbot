import AppKit
import Carbon.HIToolbox
import Foundation

// Wiring only. The helper reads no environment variables and no command-line arguments.

nonisolated(unsafe) var stopKeyAction: (() -> Void)?
/// The Stop button on the red banner (Live.swift's LiveBanner calls it, on the main thread): the same end as the stop key.
nonisolated(unsafe) var bannerStopAction: (() -> Void)?
nonisolated(unsafe) var grantStopAction: (() -> Void)?

/// Carbon hot key: Ctrl+Option+Esc. Needs no permission. Returns false if it cannot be registered.
func registerStopKey() -> Bool {
    var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
    let handler: EventHandlerUPP = { _, _, _ in
        stopKeyAction?()
        return noErr
    }
    guard InstallEventHandler(GetApplicationEventTarget(), handler, 1, &spec, nil, nil) == noErr else { return false }
    var ref: EventHotKeyRef?
    let id = EventHotKeyID(signature: OSType(0x5342_5A43), id: 1)
    let status = RegisterEventHotKey(UInt32(kVK_Escape), UInt32(controlKey | optionKey), id,
                                     GetApplicationEventTarget(), 0, &ref)
    return status == noErr && ref != nil
}

func runHelper() -> Never {
    guard Paths.prepare() else { exit(1) }

    // Single instance: a second copy exits quietly when the first holds the lock.
    let lockFd = open(Paths.lock, O_CREAT | O_RDWR, 0o600)
    guard lockFd >= 0 else { exit(1) }
    if flock(lockFd, LOCK_EX | LOCK_NB) != 0 { exit(0) }

    let log = AuditLog(dir: Paths.logDir)
    let policy = PolicyEngine()
    let services = RealServices()
    let table = SystemProcessTable()
    let tabs = TabVerifier(table: table, runner: SystemTmuxRunner(), peer: SystemSocketPeerProbe())
    let broker = Broker(policy: policy, services: services, log: log, tabs: tabs, trust: TmuxTrustStore(path: Paths.base + "/tmux-trust"))
    let server = SocketServer(path: Paths.socket, broker: broker, table: table)
    // Live mode (experimental): nothing streams until the person ticks the live box in a session panel.
    let live = RealLiveBackend()
    live.pages.recover()
    live.source.recover()
    broker.live = live
    broker.onRelaunch = {
        // The person's "Recheck" after granting a permission: macOS applies it to a new process only.
        log.record(caller: nil, tool: "helper", tier: nil, decision: "relaunch_for_permissions", session: nil, approval: nil, apps: [])
        live.pages.end(tries: 0)
        live.source.putBack()
        server.stop()
        exit(0)
    }

    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)

    services.stopKeyOK = registerStopKey()
    stopKeyAction = { broker.endAll(reason: "stop_key", personDenied: true) }
    bannerStopAction = { broker.stopFromBanner() }
    grantStopAction = { broker.endAll(reason: "grant_stop", personDenied: true) }
    // Grants: the running ones and the summaries not closed yet are kept on disk; a grant ends when its AI program does.
    broker.journalRunning = Paths.grantsRunning
    broker.journalSummaries = Paths.grantSummaries
    broker.processAlive = { pid, start in table.isAlive(pid, start: start) }

    // Told to quit (an update, a kill): sessions end first, so nothing the helper set stays behind.
    signal(SIGTERM) { _ in }        // a handler, not SIG_IGN: the programs it starts get the default back
    let term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
    term.setEventHandler {
        broker.endAll(reason: "terminated", personDenied: false)
        server.stop()
        exit(0)
    }
    term.resume()

    // Sleep, display sleep, fast user switch and screen lock end every session.
    let ws = NSWorkspace.shared.notificationCenter
    for name in [NSWorkspace.willSleepNotification, NSWorkspace.screensDidSleepNotification,
                 NSWorkspace.sessionDidResignActiveNotification] {
        ws.addObserver(forName: name, object: nil, queue: .main) { n in
            broker.endAll(reason: Broker.endReason(notice: n.name.rawValue), personDenied: false)
        }
    }
    DistributedNotificationCenter.default().addObserver(
        forName: Notification.Name("com.apple.screenIsLocked"), object: nil, queue: .main) { _ in
        broker.endAll(reason: "screen_locked", personDenied: false)
    }

    // The helper ends with ShellBot: no trusted launcher at start-up, or the last one exits, and it is over.
    // Sessions, approvals and hand-overs end as cancelled (no cooldown) before the process exits.
    let lifetime = ShellBotLifetime(table: table, watcher: SystemExitWatcher()) { note in
        if note == ShellBotLifetime.goneNote {
            broker.shellBotGone()
        } else {
            log.record(caller: nil, tool: "helper", tier: nil, decision: note, session: nil, approval: nil, apps: [])
        }
        server.stop()
        exit(0)
    }
    lifetime.start()

    guard server.start() else { exit(1) }
    log.record(caller: nil, tool: "helper", tier: nil, decision: "started:stop_key_ok=\(services.stopKeyOK)",
               session: nil, approval: nil, apps: [])
    log.logChainHead()
    broker.recoverGrants()

    // Once a second: expire approvals and sessions; idle exit after 600 s of nothing.
    var lastBusy = Date()
    var headDay = Calendar.current.component(.day, from: Date())
    Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in
        broker.tick()
        if server.connectionCount > 0 || broker.isBusy { lastBusy = Date() }
        if Date().timeIntervalSince(lastBusy) >= 600 {
            server.stop()
            exit(0)
        }
        let day = Calendar.current.component(.day, from: Date())
        if day != headDay {
            headDay = day
            log.logChainHead()
        }
    }
    app.run()
    exit(0)
}

#if SELFTEST
// The unit tests copy this executable under another name to play a fake tmux; see SelfTest.fakeTmuxMode.
if let code = SelfTest.fakeTmuxMode() { exit(code) }
exit(SelfTest.run())
#else
runHelper()
#endif
