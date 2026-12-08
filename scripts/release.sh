#!/usr/bin/env bash
# release.sh — tag + push + GitHub release for the version in version.json.
#
# Usage: scripts/release.sh [--sha <40-hex>]
#
# Workflow:
#   1. Edit code, bump version.json, add a ## v<ver> section in CHANGELOG.md
#   2. Commit with message "v<ver>: …"
#   3. Run this script
#
# The script:
#   • reads version from version.json
#   • refuses to run if the working tree is dirty (commit first)
#   • refuses if the current HEAD commit message doesn't start with "v<ver>"
#     (guards against tagging the wrong commit after a context-switch)
#   • extracts the matching ## v<ver> section from CHANGELOG.md
#   • creates the tag, pushes commits + tag, creates a GitHub release
#   • idempotent: rerunning on an already-tagged & released version is a no-op
#
# --sha <40-hex> tags that exact commit instead of HEAD, for the case where the
# release commit is not the last one (a later fix or a rebase moved HEAD). It
# checks that the commit exists, that its version.json carries this version and
# that it is an ancestor of (or equal to) HEAD, and skips the HEAD-message
# check — the only check it skips.
#
# SHELLFRAME_RELEASE_DRY_RUN=1 prints what it would tag and push and exits 0,
# without touching the network or creating a tag.
#
# Why this exists: before this script lived in-repo, the release flow was
# whatever-my-old-mac's-shell-aliases-did. After switching computers the
# aliases didn't follow, so commits piled up untagged and GitHub releases
# stopped firing while the portfolio site still polled /releases/latest.
# Keep the flow checked in so the next machine switch doesn't break it.

set -euo pipefail

DRY_RUN=${SHELLFRAME_RELEASE_DRY_RUN:-}
SHA=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --sha)
      SHA="${2-}"
      if [[ -z "$SHA" ]]; then
        echo "✗ --sha needs a 40-hex commit sha"
        exit 1
      fi
      shift 2
      ;;
    -h|--help)
      echo "usage: scripts/release.sh [--sha <40-hex>]"
      exit 0
      ;;
    *)
      echo "✗ unknown argument: $1"
      exit 1
      ;;
  esac
done

if [[ -n "$SHA" && ! "$SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "✗ --sha wants 40 hex characters, got: $SHA"
  exit 1
fi

cd "$(dirname "$0")/.."
ROOT=$(pwd)

VER=$(/usr/bin/python3 -c 'import json; print(json.load(open("version.json"))["version"])')
TAG="v$VER"

# --- preflight ---

if [[ -n "$(git status --porcelain)" ]]; then
  echo "✗ working tree dirty — commit or stash first"
  git status --short
  exit 1
fi

if [[ -n "$SHA" ]]; then
  if ! git rev-parse -q --verify "$SHA^{commit}" >/dev/null; then
    echo "✗ $SHA is not a commit in this repo"
    exit 1
  fi
  SHA_FULL=$(git rev-parse "$SHA^{commit}")
  SHA_VER=$(git show "$SHA_FULL:version.json" \
    | /usr/bin/python3 -c 'import json, sys; print(json.load(sys.stdin)["version"])')
  if [[ "$SHA_VER" != "$VER" ]]; then
    echo "✗ version.json at $SHA_FULL says $SHA_VER, not $VER"
    exit 1
  fi
  if ! git merge-base --is-ancestor "$SHA_FULL" HEAD; then
    echo "✗ $SHA_FULL is not an ancestor of HEAD — merge it first"
    exit 1
  fi
  TARGET="$SHA_FULL"
else
  HEAD_MSG=$(git log -1 --pretty=%s)
  if [[ "$HEAD_MSG" != "$TAG"* && "$HEAD_MSG" != "v$VER"* ]]; then
    echo "✗ HEAD commit message doesn't start with $TAG:"
    echo "  $HEAD_MSG"
    echo "  (did you forget to commit the version bump?)"
    exit 1
  fi
  TARGET=HEAD
fi

if ! grep -q "^## $TAG" CHANGELOG.md; then
  echo "✗ CHANGELOG.md has no '## $TAG' section"
  exit 1
fi

if [[ -n "$DRY_RUN" ]]; then
  echo "[dry-run] would tag $TAG at $TARGET ($(git rev-parse "$TARGET^{commit}"))"
  echo "[dry-run] git push origin main"
  echo "[dry-run] git push origin $TAG"
  echo "[dry-run] gh release create $TAG"
  exit 0
fi

# --- tag ---

if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  echo "• tag $TAG already exists locally"
else
  git tag "$TAG" "$TARGET"
  echo "✓ tagged $TAG at $(git rev-parse "$TARGET^{commit}")"
fi

# --- push commits + tag ---

git push origin main
git push origin "$TAG"

# --- GitHub release ---

BODY=$(/usr/bin/python3 - "$TAG" <<'PY'
import re, sys
tag = sys.argv[1]        # e.g. v0.11.12
ver = tag.lstrip("v")
text = open("CHANGELOG.md").read()
m = re.search(rf"(^## v{re.escape(ver)}.*?)(?=^## v|\Z)", text, re.MULTILINE | re.DOTALL)
if not m:
    sys.exit(f"CHANGELOG section {tag} not found")
sys.stdout.write(m.group(1).rstrip())
PY
)

if gh release view "$TAG" >/dev/null 2>&1; then
  echo "• GitHub release $TAG already exists — skipping"
else
  printf "%s\n" "$BODY" | gh release create "$TAG" \
    --title "ShellBot $TAG" --notes-file -
  echo "✓ released $TAG"
fi
