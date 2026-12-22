#!/usr/bin/env bash
# Check that every version field of the project equals VERSION.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repo_root

die() {
  printf 'error: %s\n' "$1" >&2
  exit "${2:-1}"
}

[[ $# -eq 1 && -n "$1" ]] || die "usage: scripts/check-version.sh VERSION" 2
readonly version="$1"
mismatch=0

check() {
  local file="$1" found="$2" expected="${3:-$version}"
  if [[ "$found" != "$expected" ]]; then
    printf '%s: %s\n' "$file" "${found:-no version}" >&2
    mismatch=1
  fi
}

# uv.lock stores the PEP 440 form of a pre-release, for example 0.1.0-beta.1 as 0.1.0b1.
uv_version="$(printf '%s' "$version" | sed -E 's/-alpha\./a/; s/-beta\./b/; s/-rc\./rc/')"

first_match() {
  sed -n "s/$1/\1/p" "$repo_root/$2" | head -n 1
}

for file in pyproject.toml packages/backend/pyproject.toml apps/api/pyproject.toml apps/worker/pyproject.toml; do
  check "$file" "$(first_match '^version = "\(.*\)"$' "$file")"
done
check packages/backend/src/framevory/__init__.py \
  "$(first_match '^__version__ = "\(.*\)"$' packages/backend/src/framevory/__init__.py)"
for file in apps/web/package.json apps/web/package-lock.json; do
  check "$file" "$(first_match '^  "version": "\(.*\)",$' "$file")"
done
for name in framevory framevory-api framevory-worker; do
  check "uv.lock ($name)" "$(awk -v name="name = \"$name\"" '
    $0 == name { getline; if (sub(/^version = "/, "") && sub(/"$/, "")) print; exit }
  ' "$repo_root/uv.lock")" "$uv_version"
done

[[ "$mismatch" -eq 0 ]] || die "set the version $version in the files above"
echo "version $version in every file"
