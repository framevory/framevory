#!/usr/bin/env bash
# Write the third-party notices, collect the third-party sources, or check built images.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
readonly repo_root
# shellcheck source=scripts/tool-images.sh
source "$(dirname "${BASH_SOURCE[0]}")/tool-images.sh"
readonly image_notices="/usr/share/doc/framevory/third-party-notices.txt"
export MSYS_NO_PATHCONV=1

usage() {
  cat <<'EOF'
Usage: scripts/third-party.sh notices
       scripts/third-party.sh sources OUT_DIR
       scripts/third-party.sh check BACKEND_IMAGE [WEB_IMAGE]

  notices   Download the archives and modules in third_party/manifest.toml and write
            third_party/notices/backend.txt and web.txt
  sources   Copy the archives to ship as source into OUT_DIR
  check     Compare the manifest with built images and their notices (no network)
EOF
}

host_path() {
  mkdir -p "$1"
  (cd "$1" && (pwd -W 2>/dev/null || pwd))
}

copy_files() {
  local image="$1" dir="$2" container file
  shift 2
  container="$(docker create "$image")"
  for file in "$@"; do
    docker cp --quiet "$container:$file" "$dir/${file##*/}"
  done
  docker rm --force "$container" >/dev/null
}

run_python() {
  local cache
  cache="$(host_path "${XDG_CACHE_HOME:-$HOME/.cache}/framevory-third-party")"
  docker run --rm --user "$(id -u):$(id -g)" --env HOME=/tmp \
    --volume "$repo_root:/src" --volume "$cache:/cache" --workdir /src "$@"
}

case "${1:-}" in
  notices)
    go_image="framevory/web-go:notices"
    docker build --quiet --target go --tag "$go_image" \
      --file "$repo_root/deploy/docker/web.Dockerfile" "$repo_root" >/dev/null
    work="$(host_path "$(mktemp -d)")"
    trap 'rm -rf "$work"' EXIT
    copy_files "$go_image" "$work" /out/caddy
    docker image rm "$go_image" >/dev/null
    run_python --volume "$work:/work:ro" "$python_image" \
      python scripts/third_party.py notices --cache /cache --caddy /work/caddy
    ;;
  sources)
    [[ -n "${2:-}" ]] || { usage >&2; exit 2; }
    out="$(host_path "$2")"
    run_python --volume "$out:/out" "$python_image" \
      python scripts/third_party.py sources --cache /cache --out /out
    ;;
  check)
    [[ -n "${2:-}" ]] || { usage >&2; exit 2; }
    docker run --rm --network none --read-only --entrypoint python \
      --volume "$repo_root/scripts/third_party.py:/check/third_party.py:ro" \
      --volume "$repo_root/third_party:/check/third_party:ro" --workdir /check "$2" \
      third_party.py check --notices "$image_notices"
    if [[ -n "${3:-}" ]]; then
      work="$(host_path "$(mktemp -d)")"
      trap 'rm -rf "$work"' EXIT
      copy_files "$3" "$work" /usr/bin/caddy /usr/bin/healthcheck "$image_notices"
      docker run --rm --network none --read-only --volume "$work:/work:ro" \
        --volume "$repo_root/scripts/third_party.py:/check/third_party.py:ro" \
        --volume "$repo_root/third_party:/check/third_party:ro" --workdir /check "$python_image" \
        python third_party.py check-web --caddy /work/caddy --healthcheck /work/healthcheck \
        --notices /work/third-party-notices.txt
    fi
    ;;
  -h | --help) usage ;;
  *) usage >&2; exit 2 ;;
esac
