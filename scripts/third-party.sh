#!/usr/bin/env bash
# Write the backend third-party notices, collect the third-party sources, or check an image.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
readonly repo_root
readonly python_image="python:3.13.18-slim"
export MSYS_NO_PATHCONV=1

usage() {
  cat <<'EOF'
Usage: scripts/third-party.sh notices
       scripts/third-party.sh sources OUT_DIR
       scripts/third-party.sh check BACKEND_IMAGE

  notices   Download the archives in third_party/manifest.toml and write
            third_party/notices/backend.txt
  sources   Copy the archives to ship as source into OUT_DIR
  check     Compare the manifest with a built backend image (no network)
EOF
}

cache_dir() {
  local dir="${XDG_CACHE_HOME:-$HOME/.cache}/framevory-third-party"
  mkdir -p "$dir"
  (cd "$dir" && (pwd -W 2>/dev/null || pwd))
}

run_python() {
  local cache
  cache="$(cache_dir)"
  docker run --rm --user "$(id -u):$(id -g)" --env HOME=/tmp \
    --volume "$repo_root:/src" --volume "$cache:/cache" --workdir /src "$@"
}

case "${1:-}" in
  notices)
    run_python "$python_image" python scripts/third_party.py notices --cache /cache
    ;;
  sources)
    [[ -n "${2:-}" ]] || { usage >&2; exit 2; }
    mkdir -p "$2"
    out="$(cd "$2" && (pwd -W 2>/dev/null || pwd))"
    run_python --volume "$out:/out" "$python_image" \
      python scripts/third_party.py sources --cache /cache --out /out
    ;;
  check)
    [[ -n "${2:-}" ]] || { usage >&2; exit 2; }
    docker run --rm --network none --read-only --entrypoint python \
      --volume "$repo_root/scripts/third_party.py:/check/third_party.py:ro" \
      --volume "$repo_root/third_party:/check/third_party:ro" --workdir /check "$2" \
      third_party.py check
    ;;
  -h | --help) usage ;;
  *) usage >&2; exit 2 ;;
esac
