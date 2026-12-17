#!/usr/bin/env bash
# Build sf-speech (macos/speech/sf-speech.swift), the small program that gives the live words from Apple's on-device
# speech recognition (apple_speech.py), with swiftc: no Xcode project.
#
#   scripts/build_speech_helper.sh <out_file>
#
# It needs no permission, so it is signed ad-hoc only (never with an identity: no keychain prompt). The build goes
# to a temporary name first and replaces <out_file> only when it worked.
#
# 中文摘要：用 swiftc 建 sf-speech（Apple 裝置端語音辨識的即時字小程式）。它不需要任何權限，所以只做 ad-hoc 簽章，
# 不碰鑰匙圈。先建到暫存檔，成功才換上。
set -euo pipefail

[ $# -eq 1 ] || { echo "usage: $0 <out_file>" >&2; exit 2; }
OUT="$1"
if [ "$(uname -s)" != "Darwin" ]; then echo "build_speech_helper: macOS only" >&2; exit 1; fi
# Without the developer tools, /usr/bin/swiftc would open Apple's "install the tools" dialog: check first.
DEV="$(xcode-select -p 2>/dev/null || true)"
if [ -z "$DEV" ] || [ ! -d "$DEV" ]; then echo "build_speech_helper: no developer tools (xcode-select -p)" >&2; exit 1; fi

HERE="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$HERE/macos/speech/sf-speech.swift"
mkdir -p "$(dirname "$OUT")"
TMP="$OUT.build.$$"
trap 'rm -f "$TMP"' EXIT

xcrun swiftc -O -swift-version 5 "$SRC" -o "$TMP"
codesign --force --sign - "$TMP" >/dev/null 2>&1 || true
mv -f "$TMP" "$OUT"
echo "built $OUT"
