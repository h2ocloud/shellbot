#!/usr/bin/env bash
# Make the self-signed code-signing identity "ShellBot Local Signing" once, for scripts/sign_computer_helper.sh.
#
#   scripts/make_local_signing_identity.sh [<keychain file>]     (default: this account's login keychain)
#
# Not an Apple developer certificate: it names no person or team, nobody else trusts it, and it is only used to sign
# ShellBot Computer.app on this Mac so that macOS keeps its permissions across rebuilds. The private key is made here,
# imported as non-extractable with only codesign allowed to use it, and the files are removed. The first build that
# uses it may show a macOS dialog asking to allow codesign to use the key: "Always Allow" keeps it from asking again.
# Known limit: a program running as this account can also have codesign sign with it (see the residual risks).
set -euo pipefail

NAME="ShellBot Local Signing"
KC="${1:-$HOME/Library/Keychains/login.keychain-db}"
if security find-identity -p codesigning "$KC" 2>/dev/null | grep -qF "\"$NAME\""; then
  echo "already there: $NAME"; exit 0
fi
umask 077
T="$(mktemp -d "${TMPDIR:-/tmp}/sf-sign.XXXXXX")"
trap 'rm -rf "$T"' EXIT
cat > "$T/cert.cnf" <<CNF
[req]
distinguished_name=dn
prompt=no
x509_extensions=ext
[dn]
CN=$NAME
[ext]
basicConstraints=critical,CA:false
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,codeSigning
CNF
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$T/key.pem" -out "$T/cert.pem" -days 3650 -config "$T/cert.cnf" >/dev/null 2>&1
P="$(openssl rand -hex 16)"
# OpenSSL 3 needs -legacy for a file the macOS keychain can read; LibreSSL does not know the flag.
openssl pkcs12 -export -legacy -inkey "$T/key.pem" -in "$T/cert.pem" -out "$T/id.p12" -passout "pass:$P" >/dev/null 2>&1 \
  || openssl pkcs12 -export -inkey "$T/key.pem" -in "$T/cert.pem" -out "$T/id.p12" -passout "pass:$P" >/dev/null 2>&1
security import "$T/id.p12" -k "$KC" -P "$P" -T /usr/bin/codesign -x >/dev/null
security find-identity -p codesigning "$KC" 2>/dev/null | grep -qF "\"$NAME\"" || { echo "import failed" >&2; exit 1; }
echo "made: $NAME"
