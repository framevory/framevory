#!/usr/bin/env bash
# Scan container images for known vulnerabilities that a newer package version fixes.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
readonly repo_root
readonly grype_image="anchore/grype:v0.124.0@sha256:4a04a5aa499cf7b31034a7a64adc098d642ab35b76535db878503dfacf8e9a77"
readonly services=(POSTGRES REDIS RUSTFS RESTIC)
export MSYS_NO_PATHCONV=1

usage() {
  cat <<'EOF'
Usage: scripts/scan-images.sh [--services] IMAGE...

  Scan each image with Grype. Fail when an image has a high or critical vulnerability
  that a newer package version fixes and that .grype.yaml does not accept.

  --services  Also scan the PostgreSQL, Redis, RustFS and restic images of compose.yaml

  The database stays in the Docker volume framevory-grype-db. Set GRYPE_DB_AUTO_UPDATE=false
  to use it without the daily update.
EOF
}

host_path() {
  mkdir -p "$1"
  (cd "$1" && (pwd -W 2>/dev/null || pwd))
}

images=()
while (($#)); do
  case "$1" in
    --services)
      for name in "${services[@]}"; do
        images+=("$(sed -n "s/.*\${FRAMEVORY_${name}_IMAGE:-\([^}]*\)}.*/\1/p" \
          "$repo_root/deploy/compose/compose.yaml" | head -n 1)")
      done
      ;;
    -h | --help) usage; exit 0 ;;
    -*) usage >&2; exit 2 ;;
    *) images+=("$1") ;;
  esac
  shift
done
((${#images[@]})) || { usage >&2; exit 2; }

work="$(host_path "$(mktemp -d)")"
trap 'rm -rf "$work"' EXIT

failed=()
for image in "${images[@]}"; do
  echo "== $image"
  docker image inspect "$image" >/dev/null 2>&1 || docker pull --quiet "$image" >/dev/null
  docker save --output "$work/image.tar" "$image"
  # DAC_READ_SEARCH reads the archive that the calling user saved.
  if ! docker run --rm --cap-drop ALL --cap-add DAC_READ_SEARCH --security-opt no-new-privileges \
    --env GRYPE_DB_AUTO_UPDATE --env GRYPE_DB_CACHE_DIR=/cache --volume framevory-grype-db:/cache \
    --volume "$work:/in:ro" \
    --volume "$repo_root/.grype.yaml:/grype.yaml:ro" \
    "$grype_image" --config /grype.yaml docker-archive:/in/image.tar; then
    failed+=("$image")
  fi
  rm -f "$work/image.tar"
done

if ((${#failed[@]})); then
  printf 'error: vulnerabilities to fix or accept in .grype.yaml, or no scan, in: %s\n' \
    "${failed[*]}" >&2
  exit 1
fi
echo "scan: no fixable high or critical vulnerabilities"
