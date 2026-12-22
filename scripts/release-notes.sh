#!/usr/bin/env bash
# Print the CHANGELOG.md section of VERSION, for example 1.0.0 or Unreleased.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repo_root

die() {
  printf 'error: %s\n' "$1" >&2
  exit "${2:-1}"
}

[[ $# -eq 1 && -n "$1" ]] || die "usage: scripts/release-notes.sh VERSION" 2

notes="$(awk -v heading="## [$1]" '
  index($0, heading) == 1 { found = 1; next }
  found && /^## \[/ { exit }
  found { print }
' "$repo_root/CHANGELOG.md")"
[[ -n "${notes//[[:space:]]/}" ]] || die "CHANGELOG.md has no section for $1"
printf '%s\n' "$notes"
