#!/usr/bin/env python3
"""Signing of the helper: the local self-signed identity keeps the macOS permissions across rebuilds.

scripts/make_local_signing_identity.sh makes "ShellBot Local Signing" once; scripts/sign_computer_helper.sh signs
with it when it is there and ad-hoc otherwise (always ad-hoc with --adhoc, which test builds use). Everything here runs
on a tiny fake app bundle and on throwaway keychain files in a temp folder: the account's own keychains and the
keychain search list are never touched (checked at the end).
  - no identity: ad-hoc
  - the identity is made once (a second run says it is already there); its private key cannot be exported
  - no program may use the key without the person being asked: the access list is empty, and a program that signs with
    questions switched off is refused; --check says so, and names a program that could; signing warns about one
  - with it: signed by exactly that name, hardened runtime, and a designated requirement of identifier + certificate
    leaf that is the same after signing again (that requirement is what macOS keeps the permissions under)
  - --adhoc: ad-hoc even with the identity there
  - the build script signs a test build with --adhoc, and neither script names an Apple developer identity

Skips (and exits 0) off macOS.

Run: .venv/bin/python tests_computer_signing.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIGN = HERE / "scripts" / "sign_computer_helper.sh"
MAKE = HERE / "scripts" / "make_local_signing_identity.sh"
BUILD = HERE / "scripts" / "build_computer_helper.sh"
NAME = "ShellBot Local Signing"
PROBE = """import Foundation
import Security
SecKeychainSetUserInteractionAllowed(false)
var kc: SecKeychain?
SecKeychainOpen(CommandLine.arguments[1], &kc)
let q: [CFString: Any] = [kSecClass: kSecClassIdentity, kSecMatchSearchList: [kc!], kSecReturnRef: true, kSecMatchLimit: kSecMatchLimitAll]
var found: CFTypeRef?
guard SecItemCopyMatching(q as CFDictionary, &found) == errSecSuccess, let id = (found as? [SecIdentity])?.first else { print("no identity"); exit(2) }
var key: SecKey?
SecIdentityCopyPrivateKey(id, &key)
var e: Unmanaged<CFError>?
print(SecKeyCreateSignature(key!, .rsaSignatureMessagePKCS1v15SHA256, Data("x".utf8) as CFData, &e) != nil ? "signed" : "refused")
"""
passed = failed = 0


def check(name, ok, detail=""):
    global passed, failed
    if ok:
        passed += 1
        print(f"  [PASS] {name}")
    else:
        failed += 1
        print(f"  [FAIL] {name}")
        if detail:
            print(f"         {str(detail)[:600]}")


def run(cmd, env=None, timeout=120):
    e = dict(os.environ)
    e.update(env or {})
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=e)


def info(app):
    r = run(["codesign", "-dvvv", "-r-", str(app)])
    return r.stdout + r.stderr


if sys.platform != "darwin":
    print("SKIP: macOS only")
    sys.exit(0)

search_before = run(["security", "list-keychains", "-d", "user"]).stdout
tmp = Path(tempfile.mkdtemp(prefix="sf-signtest-"))
keychains = []
try:
    app = tmp / "Fake.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    shutil.copy("/usr/bin/true", app / "Contents" / "MacOS" / "Fake")
    (app / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
        "<key>CFBundleIdentifier</key><string>test.shellbot.sign</string>"
        "<key>CFBundleExecutable</key><string>Fake</string></dict></plist>\n")

    def keychain(name):
        kc = tmp / f"{name}.keychain-db"
        run(["security", "create-keychain", "-p", "pw", str(kc)])
        run(["security", "unlock-keychain", "-p", "pw", str(kc)])
        keychains.append(kc)
        return kc

    print("── no identity")
    empty = keychain("empty")
    r = run([str(SIGN), str(app)], {"SHELLBOT_SIGN_KEYCHAIN": str(empty), "SHELLBOT_SIGN_WAIT_S": "20"})
    out = info(app)
    check("signs ad-hoc with the hardened runtime", r.returncode == 0 and "signed: ad-hoc" in r.stdout
          and "Signature=adhoc" in out and "runtime" in out, r.stdout + r.stderr + out)

    print("── the identity")
    kc = keychain("local")
    r1 = run([str(MAKE), str(kc)])
    r2 = run([str(MAKE), str(kc)])
    asks = "macOS asks every time the key is used"
    c = run([str(MAKE), "--check", str(kc)])
    check("no program may use it without asking, and it says so", asks in r1.stdout and c.returncode == 0 and c.stdout.strip() == asks, r1.stdout + c.stdout + c.stderr)
    (tmp / "probe.swift").write_text(PROBE)
    b = run(["swiftc", "-suppress-warnings", "-o", str(tmp / "probe"), str(tmp / "probe.swift")], timeout=240)
    pr = run([str(tmp / "probe"), str(kc)])
    check("a program that signs with it, questions switched off, is refused", b.returncode == 0 and pr.stdout.startswith("refused"), b.stderr[-300:] + pr.stdout)
    none = run([str(MAKE), "--check", str(empty)])
    check("--check without the identity makes none", none.returncode == 2 and "not there" in none.stdout, none.stdout)
    login = run([str(MAKE)], {"SHELLBOT_SIGN_TEST_ALLOW": "1"})
    check("the test option is refused without a keychain file of its own, before anything is looked at", login.returncode == 2 and login.stdout == "", login.stdout + login.stderr)
    check("made once; a second run leaves it", r1.returncode == 0 and "made: " + NAME in r1.stdout
          and r2.returncode == 0 and "already there" in r2.stdout, r1.stdout + r1.stderr + r2.stdout)
    ex = run(["security", "export", "-k", str(kc), "-t", "privKeys", "-f", "pkcs12", "-P", "x", "-o", str(tmp / "out.p12")])
    check("its private key cannot be exported", not (tmp / "out.p12").exists(), ex.stdout + ex.stderr)
    # From here on a key codesign may use without the question a real one asks: the option works on a throwaway file only.
    kc = keychain("allowed")
    r = run([str(MAKE), str(kc)], {"SHELLBOT_SIGN_TEST_ALLOW": "1"})
    c = run([str(MAKE), "--check", str(kc)])
    check("--check names a program that needs no question, and how to change that", r.returncode == 0 and c.returncode == 1
          and "without asking: /usr/bin/codesign" in c.stdout and "Confirm before allowing access" in c.stdout, r.stderr + c.stdout)
    run(["security", "set-key-partition-list", "-S", "apple-tool:,apple:,codesign:", "-s", "-k", "pw", str(kc)])

    print("── signing with it")
    env = {"SHELLBOT_SIGN_KEYCHAIN": str(kc), "SHELLBOT_SIGN_WAIT_S": "20"}
    r = run([str(SIGN), str(app)], env)
    out1 = info(app)
    req1 = re.search(r"designated => (.*)", out1)
    check("signing warns when the key would not ask the next time", "without asking: /usr/bin/codesign" in r.stderr, r.stderr)
    check("and says before it which button to press", "press Allow, not Always Allow" in r.stdout, r.stdout)
    check("signed by exactly that identity, hardened runtime", r.returncode == 0 and "local identity" in r.stdout
          and re.search(r"^Authority=" + NAME + "$", out1, re.M) and "runtime" in out1 and "Signature=adhoc" not in out1,
          r.stdout + r.stderr + out1)
    check("its requirement is the identifier and the certificate, not a cdhash",
          req1 and 'identifier "test.shellbot.sign" and certificate leaf = H"' in req1.group(1) and "cdhash" not in req1.group(1),
          req1.group(1) if req1 else out1)
    plist = app / "Contents" / "Info.plist"   # a new build: the bundle changed, so its cdhash does
    plist.write_text(plist.read_text().replace("</dict>", "<key>CFBundleVersion</key><string>2</string></dict>"))
    r = run([str(SIGN), str(app)], env)
    out2 = info(app)
    req2 = re.search(r"designated => (.*)", out2)
    cd1 = re.search(r"CDHash=(\w+)", out1)
    cd2 = re.search(r"CDHash=(\w+)", out2)
    check("a changed bundle signed again: new cdhash, same requirement (macOS keeps the permissions)",
          "local identity" in r.stdout and req1 and req2 and req1.group(1) == req2.group(1) and cd1 and cd2 and cd1.group(1) != cd2.group(1),
          f"{req1 and req1.group(1)} / {req2 and req2.group(1)} / {cd1 and cd1.group(1)} {cd2 and cd2.group(1)}")

    print("── --adhoc")
    r = run([str(SIGN), str(app), "--adhoc"], env)
    check("ad-hoc even with the identity there", "signed: ad-hoc" in r.stdout and "Signature=adhoc" in info(app), r.stdout)

    print("── the scripts")
    build = BUILD.read_text()
    check("the build script signs a test build with --adhoc and a real build through the signing script",
          'if [ -n "$TEST_BASE" ]; then "$HERE/scripts/sign_computer_helper.sh" "$APP" --adhoc; else "$HERE/scripts/sign_computer_helper.sh" "$APP"; fi' in build,
          "build script")
    code = "\n".join(l for p in (SIGN, MAKE) for l in p.read_text().splitlines() if not l.lstrip().startswith("#"))
    check("neither script names an Apple developer identity or a team",
          not re.search(r"Developer ID|Apple Development|Apple Distribution|TeamIdentifier|--team", code), "script code")
finally:
    for kc in keychains:
        run(["security", "delete-keychain", str(kc)])
    shutil.rmtree(tmp, ignore_errors=True)

check("the account's keychain search list is unchanged", run(["security", "list-keychains", "-d", "user"]).stdout == search_before)
print(f"Results: {passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
