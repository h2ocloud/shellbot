#!/usr/bin/env bash
# Sign "ShellBot Computer.app" (or any app bundle given) for build_computer_helper.sh.
#
#   scripts/sign_computer_helper.sh <app> [--adhoc]
#
# With the self-signed identity "ShellBot Local Signing" in this account's keychains (made once by
# scripts/make_local_signing_identity.sh), the app is signed with it: its designated requirement is then
# "this identifier and this certificate", the same on every build, so macOS keeps the Accessibility and Screen
# Recording permissions across rebuilds. Without it, or with --adhoc (test builds), or when signing with it fails or
# is not allowed in time, the app is signed ad-hoc as before (permissions then go with each new build).
# macOS asks the person each time the key is used; afterwards the key's access list is read, and a warning says so if it
# would not ask the next time ("Always Allow" was pressed, or the key is from before).
# Only that exact name is ever used: never an Apple developer identity, and none is listed or printed.
# SHELLBOT_SIGN_KEYCHAIN (tests): look only in that keychain file. While tests run (SHELLFRAME_TESTS=1) the account's own
# key is never used: each use would put a question on the person's screen, and a signed helper has their permissions.
set -euo pipefail

[ $# -ge 1 ] || { echo "usage: $0 <app> [--adhoc]" >&2; exit 2; }
APP="$1"; shift
ADHOC=0
[ "${1:-}" = "--adhoc" ] && ADHOC=1
NAME="ShellBot Local Signing"
KC="${SHELLBOT_SIGN_KEYCHAIN:-}"
[ "${SHELLFRAME_TESTS:-}" = 1 ] && [ -z "$KC" ] && ADHOC=1
WAIT_S="${SHELLBOT_SIGN_WAIT_S:-180}"   # macOS asks the person to allow the key: wait that long, then ad-hoc
MAKE="$(cd "$(dirname "$0")" && pwd)/make_local_signing_identity.sh"

identity() {
  local args=(find-identity -p codesigning)
  [ -n "$KC" ] && args+=("$KC")
  # lines look like:   1) <40 hex> "<name>" (<status>): the exact quoted name only
  security "${args[@]}" 2>/dev/null | awk -v n="\"$NAME\"" 'index($0, n) && $2 ~ /^[0-9A-F]{40}$/ { print $2; exit }'
}

sign_with() {
  local kc=()
  [ -n "$KC" ] && kc=(--keychain "$KC")
  codesign -s "$1" ${kc[@]+"${kc[@]}"} -f -o runtime "$APP" >/dev/null 2>&1 &
  local pid=$! n=0
  while kill -0 "$pid" 2>/dev/null; do
    sleep 1; n=$((n + 1))
    if [ "$n" -ge "$WAIT_S" ]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; return 1; fi
  done
  wait "$pid" || return 1
  # make sure it is our identity that signed it, nothing else (read it whole: grep -q would cut the pipe)
  local info
  info="$(codesign -dvvv "$APP" 2>&1 || true)"
  printf '%s\n' "$info" | grep -x "Authority=$NAME" >/dev/null
}

ID=""
[ "$ADHOC" = 0 ] && ID="$(identity || true)"
[ -n "$ID" ] && echo "macOS may ask whether codesign may use the key \"$NAME\": press Allow, not Always Allow (within $WAIT_S s)"
if [ -n "$ID" ] && sign_with "$ID"; then
  echo "signed: local identity \"$NAME\" (permissions stay across rebuilds)"
  [ -f "$MAKE" ] && { "$MAKE" --check ${KC:+"$KC"} >&2 || true; }
else
  [ -n "$ID" ] && echo "sign_computer_helper: signing with \"$NAME\" failed or was not allowed in time; signing ad-hoc: macOS will want both permissions again" >&2
  codesign -s - -f -o runtime "$APP" >/dev/null 2>&1
  echo "signed: ad-hoc"
fi
