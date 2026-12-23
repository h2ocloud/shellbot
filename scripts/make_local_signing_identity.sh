#!/usr/bin/env bash
# Make the self-signed code-signing identity "ShellBot Local Signing" once, for scripts/sign_computer_helper.sh.
#
#   scripts/make_local_signing_identity.sh [<keychain file>]     (default: this account's login keychain)
#   scripts/make_local_signing_identity.sh --check [<keychain file>]     who may use the key without asking; exit 1: someone may
#
# Not an Apple developer certificate: it names no person or team, nobody else trusts it, and it is only used to sign
# ShellBot Computer.app on this Mac so that macOS keeps its permissions across rebuilds. The private key is made here,
# imported as non-extractable with no program allowed to use it, and the files are removed. So macOS asks every time a
# helper is signed: a program running as this account cannot sign one of its own that would inherit the permissions.
# In that question press "Allow". "Always Allow" lets codesign, and with it any program here, sign without asking again.
# SHELLBOT_SIGN_TEST_ALLOW=1 (tests): codesign may use the key; only for a keychain file that is not in the search list.
set -euo pipefail

NAME="ShellBot Local Signing"
CHECK=0
[ "${1:-}" = "--check" ] && { CHECK=1; shift; }
KC="${1:-$HOME/Library/Keychains/login.keychain-db}"

ALLOW=""
if [ "${SHELLBOT_SIGN_TEST_ALLOW:-}" = 1 ]; then
  if [ -z "${1:-}" ] || security list-keychains 2>/dev/null | grep -qF "\"$(cd "$(dirname "$KC")" && pwd -P)/$(basename "$KC")\""; then
    echo "SHELLBOT_SIGN_TEST_ALLOW is for a throwaway keychain file only" >&2; exit 2
  fi
  ALLOW=/usr/bin/codesign
fi

# The programs that may sign with the key without a question, one per line ("any program" for no limit). Lists names only.
allowed() {
  local h
  h="$(security find-certificate -c "$NAME" "$KC" 2>/dev/null | sed -nE 's/.*"hpky"<blob>=0x([0-9A-F]+).*/\1/p' | head -1)"
  [ -n "$h" ] || { echo "the key's access list could not be read"; return 0; }
  security dump-keychain -a "$KC" 2>/dev/null | awk -v h="0x$h" '
    /^class:/ { mine = 0; sign = 0 }
    /^ *0x00000006 / && index($0, h) { mine = 1 }
    /^ *entry [0-9]+:/ { sign = 0 }
    mine && /^ *authorizations / { sign = ($0 ~ /( |:)(sign|any)( |$)/); if (sign) found = 1 }
    mine && sign && /^ *applications: <null>/ { print "any program" }
    mine && sign && /^ *[0-9]+: \// { sub(/^ *[0-9]+: /, ""); sub(/ \([^()]*\)$/, ""); print }
    END { if (!found) print "the key'"'"'s access list could not be read" }'
}

report() {
  local who
  who="$(allowed)"
  if [ -z "$who" ]; then echo "macOS asks every time the key is used"; return 0; fi
  echo "the key can be used without asking: $(printf '%s' "$who" | tr '\n' ';')"
  echo "to be asked every time: Keychain Access, the private key of \"$NAME\", Get Info, Access Control: \"Confirm before allowing access\" and remove every program from the list"
  return 1
}

if security find-identity -p codesigning "$KC" 2>/dev/null | grep -qF "\"$NAME\""; then
  if [ "$CHECK" = 1 ]; then report; exit $?; fi
  echo "already there: $NAME"; report || true; exit 0
fi
[ "$CHECK" = 0 ] || { echo "not there: $NAME"; exit 2; }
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
security import "$T/id.p12" -k "$KC" -P "$P" -T "$ALLOW" -x >/dev/null
security find-identity -p codesigning "$KC" 2>/dev/null | grep -qF "\"$NAME\"" || { echo "import failed" >&2; exit 1; }
echo "made: $NAME"
report || true
