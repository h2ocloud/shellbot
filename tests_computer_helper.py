#!/usr/bin/env python3
"""The native helper ("ShellBot Computer", macos/computer_helper/) builds, passes its own unit tests and answers the socket protocol.

Two builds of the Swift source, both ad-hoc signed with the hardened runtime and both writing under a
temp folder (the helper never touches the real config folder in a test):
  - the SELFTEST build runs its unit tests and exits; the five required names (tier, commit flag,
    frozen while pending, panel facts, mode) must each print `ok`
  - the plain test build is started directly (not through `open`) and talked to over its socket:
    `status` reports the caller, `apps` without a session is refused, a 70 KiB line gets an error,
    a second copy exits quietly while the first holds the lock
`session_request` is not called here: it would show a real panel.

Skips (and exits 0) off macOS or without swiftc: the suite also runs on Windows.

Run: .venv/bin/python tests_computer_helper.py
"""
import json
import os
import re
import shutil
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
                    r"AXIsProcessTrustedWithOptions", r"CGRequestScreenCaptureAccess", r"NSHomeDirectory|homeDirectoryForCurrentUser"):
        check(f"helper source has no {pattern}", not re.search(pattern, code))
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
                     "test_audit_log_hash_chain_detects_tamper"):
            check(f"SELFTEST: ok {name}", f"ok {name}" in lines)
        check("SELFTEST never opens the socket", not (st_base / "helper.sock").exists())
        print("  " + (results[-1] if results else "(no Results line)"))

    # ---- test_production_build_has_no_selftest -------------------------------
    # The self-test, the fake tmux mode and their marker file must not be in the product.
    pr_out = tmp / "prod-out"
    r = subprocess.run([str(BUILD), str(pr_out)], capture_output=True, text=True, timeout=600)
    check("test_production_build_has_no_selftest: the production build compiles and signs", r.returncode == 0, r.stdout + r.stderr)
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
        proc = subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sock_path = sm_base / "helper.sock"
        for _ in range(100):
            if sock_path.exists():
                break
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        check("helper started and made its socket", sock_path.exists(), f"exit={proc.poll()}")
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
            w = ask(s, {"id": "4", "tool": "wait", "args": {"approval_id": "a-none"}})
            check("wait on an unknown approval is refused", w and w.get("ok") is False, w)
            s.close()

            s = connect()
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
                      all({"time", "caller", "ai", "pane", "tool", "tier", "decision", "session", "approval", "app", "tmux", "prev"} == set(o)
                          for o in objs))
finally:
    for p in (proc, proc2):
        if p is not None and p.poll() is None:
            p.kill()
            p.wait()
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\nResults: {passed} passed, {failed} failed")
if failed:
    sys.exit(1)
print("ALL PASS")
