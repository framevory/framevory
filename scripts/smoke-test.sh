#!/usr/bin/env bash
set -euo pipefail

base_url="${1:-http://127.0.0.1:8088}"

check() {
  local description="$1"
  shift
  if "$@"; then
    echo "ok   $description"
  else
    echo "FAIL $description" >&2
    return 1
  fi
}

check "API health answers ok" \
  bash -c "curl -fsS '$base_url/api/v1/health' | grep -q '\"status\":\"ok\"'"
check "SPA index is served" \
  bash -c "curl -fsS '$base_url/' | grep -q '<div id=\"root\"></div>'"
check "SPA deep link falls back to index" \
  bash -c "curl -fsS '$base_url/app/some/route' | grep -q '<div id=\"root\"></div>'"
check "Security headers are present" \
  bash -c "curl -fsSI '$base_url/' | grep -qi '^content-security-policy:'"
