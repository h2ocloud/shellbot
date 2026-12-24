#!/usr/bin/env python3
"""The native helper ("ShellBot Computer", macos/computer_helper/) builds, passes its own unit tests and answers the socket protocol.

Two builds of the Swift source, both ad-hoc signed with the hardened runtime and both writing under a
temp folder (the helper never touches the real config folder in a test):
  - the SELFTEST build runs its unit tests and exits; the five required names (tier, commit flag,
    frozen while pending, panel facts, mode) must each print `ok`
  - the plain test build is started directly (not through `open`) and talked to over its socket:
    `status` reports the caller, `apps` without a session is refused, a 70 KiB line gets an error,
    a second copy exits quietly while the first holds the lock
  - the helper ends with ShellBot: with no trusted launcher it exits at once (`helper_exit:no_shellbot`); with a
    stand-in launcher (a tiny program signed ad-hoc with the test identifier, parent launchd, inside a fake
    `ShellBot.app/Contents/MacOS/`) it runs, and ends (`helper_exit:shellbot_gone`, exit 0, socket gone) when that
    launcher is killed
`session_request` and `ask_human` are not called here: they would show a real panel.

Skips (and exits 0) off macOS or without swiftc: the suite also runs on Windows.

Run: .venv/bin/python tests_computer_helper.py
"""
import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

if sys.platform != "darwin" or shutil.which("swiftc") is None:
    print("SKIP: needs macOS and swiftc")
    sys.exit(0)

passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        for line in str(detail).splitlines()[:12]:
            print(f"         {line}")


BUILD = HERE / "scripts" / "build_computer_helper.sh"
SRC = HERE / "macos" / "computer_helper"
EXE = "ShellBot Computer.app/Contents/MacOS/ShellBotComputer"
REQUIRED = [
    "test_tier_same_in_background_and_foreground",
    "test_commit_flag_only_raises_tier",
    "test_pending_approval_freezes_background_and_foreground_actions",
    "test_approval_panel_uses_helper_captured_facts",
    "test_mode_cannot_be_set_by_caller",
]


def build(out, base, *extra):
    return subprocess.run([str(BUILD), str(out), "--test-base", str(base), *extra],
                          capture_output=True, text=True, timeout=600)


tmp = Path(tempfile.mkdtemp(prefix="sf-computer-test-"))
proc = proc2 = None
launcher_pid = 0
try:
    # ---- source rules: no environment, no arguments, nothing prompting -------
    sources = {p.name: p.read_text(encoding="utf-8") for p in SRC.glob("*.swift")}
    code = "\n".join(re.sub(r"//.*", "", t) for t in sources.values())
    # No Process()/NSTask: a Foundation child inherits the helper's attribution; only the disclaiming spawn in Tab.swift may start programs.
    check("helper source never uses Process() or NSTask outside the self-test", not re.search(
        r"\bProcess\(\)|\bNSTask\b",
        "\n".join(re.sub(r"//.*", "", t) for n, t in sources.items() if n != "SelfTest.swift")))
    check("only Tab.swift spawns, and it disclaims responsibility and starts suspended", all(
        "posix_spawn(" not in t or n == "Tab.swift" for n, t in sources.items()) and "POSIX_SPAWN_START_SUSPENDED" in sources["Tab.swift"]
        and "responsibility_spawnattrs_setdisclaim" in sources["Tab.swift"] and "popen(" not in code and "system(" not in code)
    for pattern in (r"getenv|setenv|environ\b|processInfo\.environment\b", r"CommandLine", r"processInfo\.arguments\b",
                    r"NSHomeDirectory|homeDirectoryForCurrentUser"):
        check(f"helper source has no {pattern}", not re.search(pattern, code))
    # The prompting permission calls exist in one place only: RealLiveBackend.requestPermissions, which only the
    # `permissions` tool's "request" reaches (the person's own "Grant permissions" button, rate-limited in the helper).
    prompting = r"AXIsProcessTrustedWithOptions|CGRequestScreenCaptureAccess"
    check("the prompting permission calls live only in Live.swift",
          all(not re.search(prompting, re.sub(r"//.*", "", t)) for n, t in sources.items() if n not in ("Live.swift", "SelfTest.swift", "SelfTestLive.swift")))
    live_src = re.sub(r"//.*", "", sources.get("Live.swift", ""))
    body = live_src.split("func requestPermissions()", 1)[1] if "func requestPermissions()" in live_src else ""
    before = live_src.split("func requestPermissions()", 1)[0]
    glide = live_src[live_src.find("private func approach("):]
    glide = glide[:glide.find("\n    }\n")]
    check("the target is read again before every pointer step, also when nothing glides (no way out returns a bare nil)",
          "func changed()" in glide and glide.count("return changed()") == 2 and "let problem = changed()" in glide and "return nil" not in glide, glide[-300:])
    check("inside Live.swift they are only in requestPermissions()", bool(body) and re.search(prompting, body) is not None
          and not re.search(prompting, before))
    callers = [n for n, t in sources.items() if n not in ("SelfTest.swift", "SelfTestLive.swift", "Live.swift")
               and "requestPermissions()" in re.sub(r"//.*", "", t)]
    check("only BrokerLive.swift (the permissions tool) calls requestPermissions()", callers == ["BrokerLive.swift"])
    # The visual effects (Fx.swift): purely visual, never in the way, nothing running while no effect is shown.
    fx_src = re.sub(r"//.*", "", sources.get("Fx.swift", ""))
    check("Fx.swift: every effect window ignores the mouse, never becomes key or main, joins all spaces, and is borderless and non-activating",
          fx_src.count("ignoresMouseEvents = true") == 1 and "canBecomeKey: Bool { false }" in fx_src and "canBecomeMain: Bool { false }" in fx_src
          and ".canJoinAllSpaces" in fx_src and ".borderless, .nonactivatingPanel" in fx_src and "FxPanel(" in fx_src and "NSPanel(" not in fx_src.replace("NSPanel {", ""))
    check("Fx.swift: no repeating timer and no run loop work (Core Animation and one pending fade only)",
          not re.search(r"Timer|makeTimerSource|scheduledTimer|CADisplayLink|repeating", fx_src) and "asyncAfter" in fx_src)
    check("Fx.swift: never activates anything, and reads nothing of sessions, tiers or approvals (it cannot start, extend or approve)",
          not re.search(r"\bactivate\(|makeKey|makeMain|becomesKeyOnlyIfNeeded|Policy|Session|Tier|approv|Broker|PendingStep", fx_src))
    check("Fx.swift: reduce motion is honoured", "accessibilityDisplayShouldReduceMotion" in fx_src and "FxRules.animates(" in fx_src)
    check("Fx.swift: the frame, the cursor overlay and the field outline sit below the approval panel's window level (no status-bar level); "
          "only the field outline is taken down before a hit test (the cursor overlay never covers the arrow's tip, so it needs no take-down and never flickers); "
          "the cursor effect is drawn from the helper's own pointer posts and glide steps only",
          ".floating.rawValue - 1" in fx_src and fx_src.count("level: FxRules.belowApprovalPanel") == 3 and ".statusBar" not in fx_src
          and "fx.hideOutlineNow()" in sources["Live.swift"].split("func hitTest(")[-1].split("func focused(")[0]
          and "hideCursorNow" not in fx_src + sources["Live.swift"]
          and "fx.pointer(p, down:" in sources["Live.swift"].split("private func mouse(")[1].split("func perform(")[0]
          and sources["Live.swift"].count("fx.pointer(") == 2 and sources["Live.swift"].count("fx.follow(") == 1)
    check("the cursor overlay's window starts down and right of the arrow's tip (FxRules.overlayFrame), is never constrained back onto the screen, "
          "and moves without animation (it must never lag behind the pointer)",
          "static func overlayFrame(hotspot p: CGPoint" in fx_src and "p.x + overlayOffset" in fx_src and "constrainFrameRect" in fx_src
          and "FxRules.overlayFrame(hotspot: p" in fx_src and "animator().setFrame" not in fx_src)
    check("the overlay draws the real arrow (NSCursor.arrow.image) as a soft blue silhouette plus a fixed \"AI\" tag, and the press feedback is a layer transform, not a window resize",
          "NSCursor.arrow" in fx_src and "CIGaussianBlur" in fx_src and 'text.string = "AI"' in fx_src
          and 'keyPath: "transform.scale"' in fx_src.split("private func pressFeedback()")[1].split("private func scheduleFade")[0]
          and "glowHalo" not in fx_src and "glowWindow" not in fx_src)
    hit_src = sources["Live.swift"].split("func hitTest(")[-1].split("func focused(")[0]
    check("hit test on the helper's own window (the screen-edge frame) or macOS's see-through screen layer: the app underneath "
          "(those layers skipped, LiveRules.owner) is asked for the element at that point, and nothing read there asks (unread)",
          "AXUIElementCreateApplication(owner)" in hit_src and "LiveRules.owner(at: p, windows:" in hit_src
          and "LiveRules.hitIsScreenLayer(" in hit_src and "LiveRules.layerAnswer(" in hit_src
          and "LiveRules.underneath(" in hit_src and "pid != getpid()" in hit_src
          and "windowOwner" not in sources["Live.swift"]
          and "PanelOcclusion.isSystemScreenLayer(" in sources["Live.swift"].split("static func owner(at p:")[1].split("static func underneath(")[0]
          and "|| unread" in sources["BrokerLive.swift"])
    # The screen after an action, the listening bar, the waiting banner (LiveAfter.swift).
    bl_src = re.sub(r"//.*", "", sources["BrokerLive.swift"])
    after_src = re.sub(r"//.*", "", sources["LiveAfter.swift"])
    check("every action attaches the screen after it through the look path: one builder (screenResult) serves look, watch and the actions, "
          "and it is the only place a look with a picture is registered (the other: backgroundList, which builds no picture); both the inline step "
          "and the approved step call attachScreenAfter",
          bl_src.count("liveState.setLook(") == 2 and bl_src.count("screenResult(") == 3 and bl_src.count("attachScreenAfter(&") == 2
          and "liveState.setLook(" in bl_src.split("private func backgroundList(")[1].split("private func backgroundStop(")[0]
          and "jpeg" not in bl_src.split("private func backgroundList(")[1].split("private func backgroundStop(")[0]
          and "jpeg" not in bl_src.split("private func backgroundLook(")[1].split("private func backgroundList(")[0]
          and "live.settledFrame(after:" in bl_src and bl_src.count("AfterSpec(args, listedBefore: !(paneLook?.elements.isEmpty ?? true))") == 2
          and "step.after = AfterSpec(args, listedBefore:" in bl_src
          and 'args["after"] as? Bool) != false' in bl_src and 'elements = (args["elements"] as? Bool) ?? listedBefore' in bl_src)
    check("the settle rule is a pure function with the three times, and the capture counts only frames that began after the action",
          "static func verdict(actionAt:" in after_src and "quiet: TimeInterval = 0.25" in after_src and "maxWait: TimeInterval = 1.0" in after_src
          and "noChange: TimeInterval = 0.6" in after_src and "f.captureStart >= actionAt" in live_src)
    check("the listening bar (sf-speech) is told by its executable path from the kernel and the account database, never by a name, and is left out of the capture",
          "proc_pidpath(" in after_src and "getpwuid(getuid())" in after_src and "localizedName" not in after_src and "applicationName" not in after_src
          and "environment" not in after_src and "SpeechBar.isBar(pid: $0.processID)" in live_src)
    check("the waiting banner: only ShellBot itself (not a tab) can set it, with a fixed phrase and minutes from the session's own expiry",
          re.search(r'case "voice": out = caller\.kind == \.notInTab \? voiceTool\(id, args\)', sources["Broker.swift"]) is not None
          and 'case "waiting":' in sources["Broker.swift"].split("func voiceTool(")[1].split("// MARK: lifecycle")[0]
          and "WaitingNote.phrase(zh:" in sources["Broker.swift"] and "policy.liveSecondsLeft()" in sources["Broker.swift"]
          and 'args["minutes"]' not in sources["Broker.swift"] and 'args["text"]' not in sources["Broker.swift"].split("func voiceTool(")[1].split("// MARK: lifecycle")[0])
    check("the effects' flags arrive as `fx` next to args, read in one place in Broker.swift, and no tool reads them",
          sources["Broker.swift"].count('obj["fx"]') == 1 and "FxRules.flags(" in sources["Broker.swift"]
          and not re.search(r'args\["fx"\]|\.setFx\(', re.sub(r"//.*", "", sources["BrokerLive.swift"] + sources["Policy.swift"])))
    # Every step is visible, and the red banner has a Stop the AI cannot reach.
    live_code = re.sub(r"//.*", "", sources["Live.swift"])
    check("RealLiveBackend.perform takes the step context", "func perform(_ op: LiveOp, context: StepContext)" in live_code)
    perform_src = live_code.split("func perform(_ op: LiveOp, context: StepContext)")[-1].split("private func announce(")[0]
    glide_src = live_code.split("private func approach(")[1].split("private func announce(")[0]
    announce_src = live_code.split("private func announce(")[1].split("static func appName(")[0]
    banner_src = live_code.split("final class LiveBanner")[1]
    own_src = live_code.split("func ownPanelFrames()")[-1].split("func setFx(")[0]
    check("every performed step is announced first (pulse, banner phrase, field outline), on the main thread or a background queue, never waiting",
          perform_src.index("announce(op, context: context)") < perform_src.index("approach(target") < perform_src.index("switch op") and "fx.pulse()" in announce_src
          and "banner.note(phrase, intent: context.intent)" in announce_src and "DispatchQueue.main.async" in announce_src
          and "DispatchQueue.global(qos: .utility).async" in announce_src and "usleep" not in announce_src and ".sync" not in announce_src)
    check("the banner phrase is StepNote's fixed text plus an app name from the step's context (the pid or bundle id the request side read; the front app for keys; NSWorkspace for an open); "
          "announce and stepAppName do no hit test, never hide any effect, and no AI text goes in it (the AI's own words are a second argument, cleaned by StepNote.intent in the broker)",
          "StepNote.phrase(op.noteKind, app: stepAppName(op, context: context)" in announce_src and "NSWorkspace.shared.frontmostApplication?.localizedName" in announce_src
          and "appName(bundleID: id)" in announce_src and "context.appName(pidName:" in announce_src
          and "hitTest" not in announce_src and "hideOutlineNow" not in announce_src and "fx.hide" not in announce_src
          and not re.search(r"\.type\(let|\.setText\(let \w+, let|\.key\(let|\.title|\.value", announce_src)
          and sources["BrokerLive.swift"].count('args["intent"]') == 1 and 'StepNote.intent(args["intent"] as? String, typed: typed)' in sources["BrokerLive.swift"]
          and not re.search(r"intent", re.sub(r"//.*", "", sources["Log.swift"] + sources["Policy.swift"])))
    panel_code = re.sub(r"//.*", "", sources["Panel.swift"])
    check("the AI's words leave the banner before any window of the helper is seen: the one place that shows a window says so first, "
          "every close says so once, and the banner has one place that writes them",
          panel_code.count("HelperWindows.opened()") == 1 and panel_code.count("HelperWindows.closed()") == 1
          and 0 < panel_code.index("HelperWindows.opened()") < panel_code.index("p.orderFrontRegardless()") and panel_code.count("orderFrontRegardless()") == 1
          and "FloatingPanel(contentRect" not in re.sub(r"//.*", "", sources["Services.swift"] + sources["Broker.swift"] + sources["BrokerLive.swift"])
          and banner_src.count("said.stringValue = ") == 1 and "HelperWindows.open == 0 ? intent : nil" in banner_src)
    check("typing and keys outline the focused field's frame (the old round glow is gone); a press or set_text and the pointer steps show the AI's cursor through the glide and the pointer posts",
          "case .type, .key:" in announce_src and "focusedElement()" in announce_src and "fx.outline(around: f)" in live_code
          and "FxRules.glowCentre(" in live_code and "glowFrontWindow" not in live_code and "showRing" not in live_code and "fx.glow(" not in live_code)
    check("the glide moves the real pointer with CGWarpMouseCursorPosition in 60 Hz steps from FxRules, hands the mouse back after every warp (CGAssociateMouseAndMouseCursorPosition(1)), "
          "never posts a mouse event along the path (a warp makes no mouse-moved event: nothing is hovered), and only runs with the cursor effect on",
          "CGWarpMouseCursorPosition(p)" in glide_src and "CGAssociateMouseAndMouseCursorPosition(1)" in glide_src
          and glide_src.index("CGWarpMouseCursorPosition(p)") < glide_src.index("CGAssociateMouseAndMouseCursorPosition(1)")
          and "FxRules.glideDuration(" in glide_src and "FxRules.glideSteps(" in glide_src and "FxRules.glidePoint(" in glide_src
          and "guard fx.cursorEnabled" in glide_src and "fx.reducedMotion()" in glide_src
          and not re.search(r"mouseMoved|\.post\(|mouse\(|CGEvent\(mouse|post\(", glide_src)
          and live_code.count("CGWarpMouseCursorPosition") == 1 and live_code.count("CGAssociateMouseAndMouseCursorPosition") == 1)
    check("the glide stops with person_active when the person's own input is newer than the glide's start, and hit-tests the target again on arrival "
          "(LiveRules.arrivalProblem: screen_changed when role, title or app differ) before anything is posted",
          'return "person_active"' in glide_src and "LiveRules.personMovedDuringGlide(" in glide_src
          and "LiveRules.arrivalProblem(expected: context.expected" in glide_src and "hitTest(target)" in glide_src
          and "static func arrivalProblem(" in live_code and 'return "screen_changed"' in live_code)
    check("the request side hands every step its context: the checked hit (a click, drag or scroll's; for press and set_text what the point read), both for an immediate and for a queued step",
          "live.perform(op, context: context)" in re.sub(r"//.*", "", sources["BrokerLive.swift"])
          and re.search(r"context = step\.context\n\s*context\.answeredAt = answered\n\s*error = live\.perform\(step\.op, context: context\)", re.sub(r"//.*", "", sources["BrokerLive.swift"]))
          and "StepContext(point: session.background ? nil : target, expected: arrival" in sources["BrokerLive.swift"]
          and ": target.flatMap { live.hitTest($0) }" in sources["BrokerLive.swift"])
    check("a background step has no point and is compared with its listed element, not with what covers it on screen; it never glides "
          "(only the banner's text line, no pulse), and the backend re-reads the element's role and label before AXPress or setting its value",
          "arrival = session.background ? HitInfo(role: e.role, title: e.title" in sources["BrokerLive.swift"]
          and "context.background = session.background" in sources["BrokerLive.swift"]
          and "if context.background { noteOnBanner(op, context: context); return performInBackground(op, context: context) }" in sources["Live.swift"]
          and sources["Live.swift"].index("if context.background { noteOnBanner(") < sources["Live.swift"].index("announce(op, context: context)  ")
          and "e.title == String(RealLiveBackend.label(el).prefix(80))" in sources["Live.swift"])
    check("the cursor target of a pressed or filled element comes from the frame from the last look: announce never sends the element a message or changes its timeout (the step's own press or set-value call keeps the default)",
          "AXUIElementSetMessagingTimeout" not in announce_src and "RealLiveBackend.frame(el)" not in announce_src
          and "op = .press(ref, e.frame)" in sources["BrokerLive.swift"] and "op = .setText(ref, text, e.frame)" in sources["BrokerLive.swift"])
    check("the banner's text panel is click-through (ignoresMouseEvents = true) and not a FloatingPanel; only its Stop panel is a FloatingPanel that takes clicks; both are non-activating on every space; ownPanelFrames() adds the Stop panels only (an AI pointer step there is refused)",
          banner_src.count("ignoresMouseEvents = true") == 1 and banner_src.count("FloatingPanel(") == 1 and banner_src.count("NSPanel(") == 1
          and re.search(r"t\.ignoresMouseEvents = true", banner_src) and "ignoresMouseEvents = false" not in banner_src
          and banner_src.count(".nonactivatingPanel") == 2 and ".canJoinAllSpaces" in banner_src and "var stopPanels: [NSPanel] { items.map { $0.stop } }" in banner_src
          and "banner.stopPanels" in own_src and "banner.panels" not in own_src and "textPanel" not in own_src and "$0.text" not in own_src
          and "LiveRules.hitsPanel(p, panels: live.ownPanelFrames())" in re.sub(r"//.*", "", sources["BrokerLive.swift"]))
    check("the banner's Stop button ends every session like the stop key: bannerStopAction in main.swift -> Broker.stopFromBanner -> endAll(banner_stop, personDenied: true)",
          "bannerStopAction?()" in banner_src
          and re.search(r"bannerStopAction = \{ broker\.stopFromBanner\(\) \}", sources["main.swift"])
          and re.search(r'func stopFromBanner\(\)\s*\{\s*endAll\(reason: "banner_stop", personDenied: true\)\s*\}', sources["Broker.swift"])
          and "banner_stop" in sources["Broker.swift"].split("Why sessions last ended")[1].split("\n")[0])
    grant_src = sources["GrantPanel.swift"]
    check("a running grant is wired in main.swift: the badge's Stop ends everything, the grant journal has its paths, grants end with their AI program, and left-over grants are recovered at start",
          re.search(r'grantStopAction = \{ broker\.endAll\(reason: "grant_stop", personDenied: true\) \}', sources["main.swift"])
          and "broker.journalRunning = Paths.grantsRunning" in sources["main.swift"]
          and "broker.journalSummaries = Paths.grantSummaries" in sources["main.swift"]
          and "broker.processAlive = { pid, start in table.isAlive(pid, start: start) }" in sources["main.swift"]
          and "broker.recoverGrants()" in re.sub(r"//.*", "", sources["main.swift"])
          and "@objc func stopClicked() { grantStopAction?() }" in grant_src
          and "FloatingPanel(contentRect: NSRect(x: 0, y: 0, width: w, height: GrantBadge.height)" in grant_src
          and "isBusy" in sources["Broker.swift"] and "policy.hasGrant" in sources["Broker.swift"])
    live_src = sources["Live.swift"]
    check("the grant badge and the red banner show over an app in full screen, stay on 'Hide Others' and are built again when screens change",
          "static let behavior: NSWindow.CollectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]" in grant_src
          and "p.collectionBehavior = GrantBadge.behavior" in grant_src and "p.canHide = false" in grant_src
          and "NSApplication.didChangeScreenParametersNotification" in grant_src
          and "static let behavior: NSWindow.CollectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle, .fullScreenAuxiliary]" in live_src
          and "p.collectionBehavior = LiveBanner.behavior" in live_src and "p.canHide = false" in live_src
          and live_src.count("NSApplication.didChangeScreenParametersNotification") >= 1
          and "[.canJoinAllSpaces, .stationary, .ignoresCycle]\n" not in grant_src)
    check("the system's sleep notices end sessions and grants as 'sleep', not by their own names",
          "broker.endAll(reason: Broker.endReason(notice: n.name.rawValue), personDenied: false)" in sources["main.swift"]
          and "n.name.rawValue, personDenied" not in sources["main.swift"])
    check("the free-run hint is a plain panel line (not a warning), counted per live session, and names the real checkbox label",
          "PanelLine(text: s.freeHintText, warn: false, hint: true)" in sources["BrokerLive.swift"]
          and "liveState.countPanel(session.id)" in sources["BrokerLive.swift"] and "panelCounts.removeAll()" in sources["BrokerLive.swift"]
          and "freeBox.trimmingCharacters" in sources["Panel.swift"] and len(re.findall(r"freeHint: \"", sources["Panel.swift"])) == 2)
    # The lifetime and the hand-over: shape checks on the source, so a later edit cannot quietly drop them.
    check("the helper watches its ShellBot launcher with a kqueue exit source, not a poll",
          "makeProcessSource" in sources["Lifetime.swift"] and ".exit" in sources["Lifetime.swift"]
          and "ShellBotLifetime(" in sources["main.swift"] and "lifetime.start()" in sources["main.swift"])
    check("the launcher rule is TrustedClients.isLauncher, used by the lifetime and by the tab scan (one rule)",
          "TrustedClients.isLauncher(" in sources["Lifetime.swift"] and "isLauncher(l, table: table" in sources["Tab.swift"]
          and "strictCheck" not in sources["Lifetime.swift"])
    check("the exit log lines are fixed tokens and the idle rule (600 s) is still there",
          "helper_exit:shellbot_gone" in sources["Lifetime.swift"] and "helper_exit:no_shellbot" in sources["Lifetime.swift"]
          and ">= 600" in sources["main.swift"])
    handback = re.search(r"func handBackClicked\(\)\s*\{(.*?)\n    \}", sources["Panel.swift"], re.S)
    check("the hand-back button goes through the same accepts() gate as Allow (hardware click + CoverGate)",
          bool(handback) and 'accepts(allowButton, "handback")' in handback.group(1)
          and "pressBegan(cleanFor: CoverGate.cleanSeconds)" in sources["Panel.swift"][sources["Panel.swift"].index("model.kind == .handoff"):]
          and sources["Panel.swift"].count("HardwareClick.isGenuine(") == 1, handback and handback.group(1))
    check("only the panel resolves a hand-over: no tool name in the broker calls resolveHandoff",
          len(re.findall(r"resolveHandoff\(", sources["Broker.swift"])) == 1 and "func applyHandoffResult" in sources["Broker.swift"])
    plist = (SRC / "Info.plist").read_text(encoding="utf-8")
    check("Info.plist: bundle id, name, agent app, nothing that opens a door",
          "com.h2ocloud.shellframe.computer" in plist and "ShellBot Computer" in plist and "<key>LSUIElement</key>" in plist
          and not any(k in plist for k in ("CFBundleURLTypes", "NSAppleScriptEnabled", "NSServices", "CFBundleDocumentTypes")))

    # ---- SELFTEST build ------------------------------------------------------
    st_out, st_base = tmp / "st-out", tmp / "st-base"
    r = build(st_out, st_base)
    check("SELFTEST build compiles and signs", r.returncode == 0, r.stdout + r.stderr)
    check("build prints a cdhash and the runtime flag", "CDHash=" in r.stdout and "runtime" in r.stdout, r.stdout)
    if r.returncode == 0:
        run = subprocess.run([str(st_out / EXE)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        lines = run.stdout.splitlines()
        results = [l for l in lines if l.startswith("Results:")]
        check("SELFTEST exits 0 with no failure", run.returncode == 0 and results and results[-1].endswith(" 0 failed"),
              run.stdout + run.stderr)
        check("SELFTEST has no FAIL line", not any(l.startswith("FAIL") for l in lines), "\n".join(l for l in lines if l.startswith("FAIL")))
        for name in REQUIRED:
            check(f"SELFTEST: ok {name}", f"ok {name}" in lines)
        for name in ("test_foreign_tmux_socket_is_not_a_tab", "test_default_tmux_socket_is_a_tab", "test_ai_signature_table",
                     "test_pi_via_node_argv_is_unverified", "test_unverified_ai_is_shown_and_reported", "test_panel_hit_test",
                     "test_read_actions_never_reach_l3", "test_session_without_shellbot_client_is_refused",
                     "test_real_tab_with_shellbot_client_is_accepted", "test_panel_marks_unusual_session_name_and_command",
                     "test_tab_check_is_cached_and_rechecked", "test_tab_check_failure_fails_closed",
                     "test_fake_tmux_script_is_never_run", "test_fake_tmux_binary_is_never_run",
                     "test_zshrc_child_is_not_a_shellbot_client", "test_tmux_drift_fails_closed",
                     "test_tmux_upgrade_refused_until_restart", "test_runner_times_out_and_reaps",
                     "test_runner_environment_is_minimal", "test_socket_peer_probe_returns_listener_pid",
                     "test_ai_kind_uses_strict_dynamic_check", "test_real_strict_check_on_own_process",
                     "test_occlusion_blocks_clicks", "test_new_window_does_not_reset_cooldown",
                     "test_hit_under_the_frame_skips_macos_screen_layers_and_finds_the_app",
                     "test_hit_under_the_frame_terminal_and_send_still_ask_unread_asks",
                     "test_global_rate_limit", "test_three_denies_lock_out",
                     "test_cover_over_facts_area_blocks_allow", "test_cover_removed_between_down_and_up_is_rejected",
                     "test_click_too_soon_after_cover_is_rejected", "test_clean_press_is_accepted",
                     "test_spawned_child_has_no_extra_descriptors", "test_peer_probe_gives_up_on_a_full_backlog",
                     "test_repeated_client_pid_is_refused", "test_client_must_be_connected_to_the_server",
                     "test_real_unix_socket_pairing_in_process_table", "test_tmux_change_is_shown_and_recorded_on_approval",
                     "test_tmux_cdhash_is_logged", "test_old_bookkeeping_is_pruned",
                     "test_rate_limit_one_pending_approval_globally", "test_rate_limit_300_seconds_after_deny",
                     "test_rate_limit_ten_requests_per_hour", "test_pane_identity_mismatch_refused", "test_not_in_tab_refused",
                     "test_unknown_ai_refused", "test_line_limit_64kib", "test_commit_words_in_three_languages",
                     "test_audit_log_hash_chain_detects_tamper",
                     "test_helper_exits_when_shellbot_exits", "test_helper_exits_without_shellbot_at_start",
                     "test_shellbot_exit_cancels_sessions_without_cooldown", "test_launcher_rule_is_the_tab_checks_rule",
                     "test_ask_human_freezes_session_until_handed_back", "test_ask_human_needs_hardware_click",
                     "test_ask_human_ends_without_cooldown", "test_ask_human_is_l0_and_needs_a_session",
                     "test_fx_flags_absent_or_odd_is_on_only_false_is_off",
                     "test_fx_screen_frame_shows_only_for_a_live_session_with_its_switch_on",
                     "test_fx_cursor_glow_fades_1_5_seconds_after_the_last_action", "test_fx_reduce_motion_means_no_animation",
                     "test_fx_geometry_is_a_thin_ring_and_the_overlay_never_covers_the_tip", "test_fx_switches_reach_the_backend_and_change_nothing_else",
                     "test_glide_duration_easing_steps_and_endpoints", "test_overlay_window_never_contains_the_arrow_tip",
                     "test_field_outline_frame_comes_from_the_focused_fields_frame",
                     "test_arrival_recheck_acts_on_the_same_hit_and_refuses_a_changed_one",
                     "test_person_moving_during_the_glide_stops_the_step", "test_banner_app_name_comes_from_the_steps_context",
                     "test_step_banner_phrases_are_fixed_and_never_carry_the_ais_text",
                     "test_step_outline_lands_on_the_target_frame_only_when_it_is_on_a_display",
                     "test_free_run_hint_shows_from_the_third_panel_of_a_session",
                     "test_banner_stop_ends_everything_like_the_stop_key_with_a_cooldown",
                     "test_settle_decides_from_frame_times_the_screen_has_stopped_moving",
                     "test_live_actions_carry_the_screen_after_them_and_it_becomes_the_look",
                     "test_live_approved_step_carries_the_screen_too",
                     "test_watch_baseline_is_the_end_of_the_last_action_when_newer_than_the_last_look",
                     "test_sf_speech_bar_is_told_by_its_exact_path_never_a_look_alike",
                     "test_waiting_phrase_is_fixed_and_its_minutes_are_the_helpers_own",
                     "test_voice_waiting_shows_until_a_step_or_the_end_and_a_tab_cannot_ask"):
            check(f"SELFTEST: ok {name}", f"ok {name}" in lines)
        check("SELFTEST never opens the socket", not (st_base / "helper.sock").exists())
        print("  " + (results[-1] if results else "(no Results line)"))

    # ---- test_production_build_has_no_selftest -------------------------------
    # The self-test, the fake tmux mode and their marker file must not be in the product.
    pr_out = tmp / "prod-out"
    r = subprocess.run([str(BUILD), str(pr_out)], capture_output=True, text=True, timeout=600, env={**os.environ, "SHELLFRAME_TESTS": "1"})
    check("test_production_build_has_no_selftest: the production build compiles and signs", r.returncode == 0, r.stdout + r.stderr)
    check("a build in a test never uses the person's signing key", "signed: ad-hoc" in r.stdout and "local identity" not in r.stdout, r.stdout)
    if r.returncode == 0:
        exe = pr_out / EXE
        names = subprocess.run(["nm", "-a", str(exe)], capture_output=True, text=True).stdout
        undefined = subprocess.run(["nm", "-u", str(exe)], capture_output=True, text=True).stdout
        strs = subprocess.run(["strings", "-a", str(exe)], capture_output=True, text=True).stdout
        everything = names + "\n" + strs
        for needle in ("SelfTest", "fakeTmux", "SELFTEST", "ran-marker", "envdump", "TestPaths", "test.shellbot.app"):
            check(f"test_production_build_has_no_selftest: no {needle!r} in the binary", needle not in everything)
        check("test_production_build_has_no_selftest: no _NSGetExecutablePath import", "_NSGetExecutablePath" not in undefined, undefined)
        plist = pr_out / "ShellBot Computer.app" / "Contents" / "Info.plist"
        check("test_production_build_has_no_selftest: the bundle id is com.h2ocloud.shellframe.computer",
              "<string>com.h2ocloud.shellframe.computer</string>" in plist.read_text(encoding="utf-8", errors="replace")
              or subprocess.run(["plutil", "-extract", "CFBundleIdentifier", "raw", str(plist)], capture_output=True, text=True).stdout.strip()
              == "com.h2ocloud.shellframe.computer")
    shutil.rmtree(pr_out, ignore_errors=True)

    # ---- protocol smoke test -------------------------------------------------
    sm_out, sm_base = tmp / "sm-out", tmp / "sm-base"
    r = build(sm_out, sm_base, "--no-selftest")
    check("plain test build compiles and signs", r.returncode == 0, r.stdout + r.stderr)
    if r.returncode == 0:
        exe = str(sm_out / EXE)
        # No ShellBot running: the helper ends at once, with its reason in the log, and never opens its socket.
        nb = subprocess.run([exe], stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
        nb_logs = sorted((sm_base / "log").glob("*.jsonl"))
        nb_text = nb_logs[0].read_text(encoding="utf-8") if nb_logs else ""
        check("test_helper_exits_without_shellbot_at_start: with no ShellBot launcher the real binary exits 0 at once",
              nb.returncode == 0 and not (sm_base / "helper.sock").exists(), (nb.returncode, nb.stderr[:200]))
        check("test_helper_exits_without_shellbot_at_start: and logs helper_exit:no_shellbot", "helper_exit:no_shellbot" in nb_text, nb_text[-300:])
        # A stand-in ShellBot launcher: a program signed ad-hoc with the test identifier, inside a fake app folder,
        # whose parent is launchd (started by a shell that exits at once).
        fake_dir = tmp / "fake" / "ShellBot.app" / "Contents" / "MacOS"
        fake_dir.mkdir(parents=True)
        (tmp / "sleeper.swift").write_text("import Foundation\nsleep(600)\n", encoding="utf-8")
        fake_exe = fake_dir / "shellframe-test"
        fr = subprocess.run(["swiftc", "-O", "-o", str(fake_exe), str(tmp / "sleeper.swift")], capture_output=True, text=True, timeout=300)
        fr2 = subprocess.run(["codesign", "--force", "-s", "-", "-i", "test.shellbot.app", str(fake_exe)], capture_output=True, text=True, timeout=60)
        check("the stand-in ShellBot launcher builds and signs", fr.returncode == 0 and fr2.returncode == 0, fr.stderr + fr2.stderr)
        launcher_pid = 0
        if fr.returncode == 0 and fr2.returncode == 0:
            started = subprocess.run(["/bin/sh", "-c", f'"{fake_exe}" >/dev/null 2>&1 & echo $!'], capture_output=True, text=True, timeout=30)
            launcher_pid = int(started.stdout.strip() or 0)
            time.sleep(0.3)
        # The note of a helper that crashed: this number belongs to another process now, so nothing is touched and it is dropped.
        (sm_base / "page-names").write_text(json.dumps([{"pid": launcher_pid, "started": 1}]), encoding="utf-8")
        # The same for the input source: "plain" names none that exists, so it cannot be the one that is on, and nothing is switched.
        (sm_base / "input-source").write_text(json.dumps({"was": "test.none", "plain": "test.other", "at": time.time()}), encoding="utf-8")
        proc = subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sock_path = sm_base / "helper.sock"
        for _ in range(100):
            if sock_path.exists():
                break
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        check("helper started and made its socket", sock_path.exists(), f"exit={proc.poll()}")
        check("and settled the note a crashed helper left", not (sm_base / "page-names").exists())
        check("…and the one about the input source", not (sm_base / "input-source").exists())
        if sock_path.exists():
            check("socket is 0600", (sock_path.stat().st_mode & 0o777) == 0o600, oct(sock_path.stat().st_mode))
            check("lock file and log folder are private",
                  (sm_base / "helper.lock").exists() and (sm_base / "log").is_dir()
                  and (sm_base / "log").stat().st_mode & 0o777 == 0o700)

            def connect():
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.settimeout(10)
                s.connect(str(sock_path))
                return s

            def ask(s, obj):
                s.sendall((json.dumps(obj) + "\n").encode())
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
                return json.loads(buf) if buf else None

            s = connect()
            st = ask(s, {"id": "1", "tool": "status", "args": {}})
            res = (st or {}).get("result", {})
            check("status works", bool(st) and st.get("ok") is True and st.get("id") == "1", st)
            check("status reports the caller", res.get("caller", {}).get("kind") in ("in_tab", "not_in_tab")
                  and "ai" in res.get("caller", {}), res)
            check("status reports version, permissions, stop key and no session",
                  isinstance(res.get("version"), str) and isinstance(res.get("accessibility"), bool)
                  and isinstance(res.get("screen_recording"), bool) and isinstance(res.get("stop_key_ok"), bool)
                  and res.get("session") is None, res)
            ap = ask(s, {"id": "2", "tool": "apps", "args": {}})
            check("apps without a session is refused", ap and ap.get("ok") is False and "result" not in ap
                  and ap.get("status") in ("no_session", "not_in_tab", "stop_key_unavailable"), ap)
            nx = ask(s, {"id": "3", "tool": "mac_press", "args": {}})
            check("an L2 tool is not_implemented", nx and nx.get("ok") is False and nx.get("status") == "not_implemented", nx)
            ah = ask(s, {"id": "3b", "tool": "ask_human", "args": {"reason": "x"}})
            check("ask_human from outside a tab is refused (no panel)", ah and ah.get("ok") is False and ah.get("status") == "not_in_tab", ah)
            w = ask(s, {"id": "4", "tool": "wait", "args": {"approval_id": "a-none"}})
            check("wait on an unknown approval is refused", w and w.get("ok") is False, w)
            s.close()

            s = connect()
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):      # it may answer and close before the whole line is sent
                s.sendall(b"x" * (70 * 1024) + b"\n")
            buf = b""
            try:
                while not buf.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
            except OSError:
                pass
            err = json.loads(buf) if buf.strip() else None
            check("a 70 KiB line gets an error", err and err.get("ok") is False and err.get("status") == "line_too_long", buf[:200])
            try:
                s.settimeout(5)
                closed = s.recv(1) == b""
            except OSError:
                closed = True
            check("and the connection is closed", closed)
            s.close()

            s = connect()
            check("the helper still answers after that", (ask(s, {"id": "5", "tool": "status"}) or {}).get("ok") is True)
            s.close()

            # Single instance: a second copy sees the lock and exits 0.
            proc2 = subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                code2 = proc2.wait(timeout=15)
            except subprocess.TimeoutExpired:
                code2 = None
            check("a second copy exits 0 while the first holds the lock", code2 == 0, code2)
            check("the first copy is still running", proc.poll() is None)

            logs = sorted((sm_base / "log").glob("*.jsonl"))
            check("the audit log exists with mode 0600", bool(logs) and (logs[0].stat().st_mode & 0o777) == 0o600)
            if logs:
                import hashlib
                lines = logs[0].read_text(encoding="utf-8").splitlines()
                objs = [json.loads(l) for l in lines]
                chain_ok = all(objs[i]["prev"] == hashlib.sha256(lines[i - 1].encode()).hexdigest() for i in range(1, len(objs)))
                check("the log is a hash chain", len(objs) >= 4 and objs[0]["prev"] == "0" * 64 and chain_ok, lines[:2])
                check("the log has the fixed fields and no free text",
                      all({"time", "caller", "ai", "pane", "tool", "tier", "decision", "session", "approval", "app", "role", "title", "tmux", "prev"} == set(o)
                          for o in objs) and all(o["role"] is None and o["title"] is None for o in objs))   # named by live steps only

            # Told to quit: everything ends first, then exit 0 (a signal's default would skip it).
            proc.terminate()
            try:
                term_code = proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                term_code = None
            check("told to quit, it ends every session first and exits 0", term_code == 0 and not sock_path.exists() and any(
                "terminated:sessions=" in p.read_text(encoding="utf-8") for p in (sm_base / "log").glob("*.jsonl")), term_code)
            proc = subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(100):
                if sock_path.exists() or proc.poll() is not None:
                    break
                time.sleep(0.1)

            # The helper ends with ShellBot: kill the stand-in launcher and the helper follows, exit 0.
            if launcher_pid:
                os.kill(launcher_pid, signal.SIGTERM)
                try:
                    code_end = proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    code_end = None
                check("test_helper_exits_when_shellbot_exits: the helper exits 0 within seconds of its ShellBot launcher",
                      code_end == 0, code_end)
                check("test_helper_exits_when_shellbot_exits: and its socket is gone", not sock_path.exists())
                end_text = logs[0].read_text(encoding="utf-8") if logs else ""
                check("test_helper_exits_when_shellbot_exits: the log says helper_exit:shellbot_gone",
                      "helper_exit:shellbot_gone" in end_text, end_text[-300:])
                launcher_pid = 0
finally:
    if launcher_pid:
        try:
            os.kill(launcher_pid, signal.SIGTERM)       # only the stand-in this test started
        except OSError:
            pass
    for p in (proc, proc2):
        if p is not None and p.poll() is None:
            p.kill()
            p.wait()
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\nResults: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
