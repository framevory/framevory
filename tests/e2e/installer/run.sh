#!/usr/bin/env bash
# End-to-end installer test: signed bundles from a local registry on privileged OS containers.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$here/../../.." && pwd)"
readonly here repo_root
readonly REGISTRY_NAME="fv-e2e-registry"
readonly REGISTRY="127.0.0.1:5000/framevory"
readonly WORK="$repo_root/dist/e2e"
readonly BUNDLES="$WORK/bundles"
readonly RELEASE_SERVER="http://127.0.0.1:8098"
readonly SYSTEMD_SYSTEM="ubuntu:24.04"
readonly SYSTEMD_IMAGE="fv-e2e-systemd"
readonly BUNDLE_FILES=(framevory-1.0.0.tar.gz framevory-1.1.0.tar.gz framevory-1.2.0.tar.gz framevory-1.3.0.tar.gz)

SYSTEMS=()
PREFLIGHT_SYSTEMS=(ubuntu:22.04 debian:12)
BUILD=1
KEEP=0

say() { printf '%s\n' "$*"; }

die() {
  printf 'error: %s\n' "$1" >&2
  exit "${2:-1}"
}

# Docker Desktop on Windows must get container paths unchanged.
docker() { MSYS_NO_PATHCONV=1 command docker "$@"; }

usage() {
  cat <<'EOF'
Usage: tests/e2e/installer/run.sh [--system IMAGE]... [--no-build] [--keep]

  --system IMAGE   Test this OS image (default: ubuntu:24.04 and debian:13)
  --no-build       Use the bundles in dist/e2e from an earlier run
  --keep           Keep the test server containers for inspection
EOF
}

parse_arguments() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --system) SYSTEMS+=("${2:?--system needs an image}"); shift ;;
      --no-build) BUILD=0 ;;
      --keep) KEEP=1 ;;
      -h | --help) usage; exit 0 ;;
      *) usage >&2; die "unknown option: $1" 2 ;;
    esac
    shift
  done
  [[ "${#SYSTEMS[@]}" -gt 0 ]] || SYSTEMS=(ubuntu:24.04 debian:13)
}

start_registry() {
  docker rm -f "$REGISTRY_NAME" >/dev/null 2>&1 || true
  docker run -d --name "$REGISTRY_NAME" -p 127.0.0.1:5000:5000 \
    -v fv-e2e-registry:/var/lib/registry registry:3 >/dev/null
}

sign_bundle() {
  local folder="$1" key="$2" files
  openssl pkey -in "$key" -pubout -out "$folder/release-key.pub"
  (
    cd "$folder"
    mapfile -t files < <(awk '{sub(/^\*/, "", $2); print $2}' SHA256SUMS)
    sha256sum "${files[@]}" >SHA256SUMS
    openssl pkeyutl -sign -inkey "$key" -rawin -in SHA256SUMS -out SHA256SUMS.sig
  )
  tar -C "$BUNDLES" --owner=0 --group=0 --numeric-owner -czf "$folder.tar.gz" "$(basename "$folder")"
}

derive_bundle() {
  local version="$1" key="$2" change="${3:-}" target="$BUNDLES/framevory-$1"
  rm -rf -- "$target" "$target.tar.gz"
  cp -R "$BUNDLES/framevory-1.0.0" "$target"
  sed -i "s/^FRAMEVORY_VERSION=.*/FRAMEVORY_VERSION=$version/" "$target/release.env"
  if [[ "$change" == "unhealthy" ]]; then
    sed -i "s|/api/v1/health', timeout=3|/api/v1/missing', timeout=3|" "$target/compose.yaml"
    grep -q "/api/v1/missing" "$target/compose.yaml" || die "the health check was not changed"
  fi
  sign_bundle "$target" "$key"
}

build_bundles() {
  mkdir -p "$WORK/keys" "$BUNDLES"
  local name
  for name in release other; do
    [[ -f "$WORK/keys/$name.pem" ]] || openssl genpkey -algorithm ed25519 -out "$WORK/keys/$name.pem"
  done
  bash "$repo_root/scripts/release-bundle.sh" --version 1.0.0 --registry "$REGISTRY" \
    --key "$WORK/keys/release.pem" --out "$BUNDLES" --source-url "$RELEASE_SERVER" \
    --allow-dirty --allow-other-key
  derive_bundle 1.1.0 "$WORK/keys/release.pem"
  derive_bundle 1.2.0 "$WORK/keys/release.pem" unhealthy
  derive_bundle 1.3.0 "$WORK/keys/other.pem"
}

write_answers() {
  cat >"$WORK/answers.yaml" <<'EOF'
instance_name: E2E Studio
public_url: http://localhost
local_folders:
  - id: photos
    name: Photos
    host_path: /srv/photos
backup:
  enabled: true
  schedule: "0 3 * * *"
  retention_days: 7
  repository: /srv/framevory-backups
admin:
  email: admin@e2e.test
  name: E2E Admin
  organization: E2E Studio
  password_file: /root/admin-password
EOF
}

copy_files() {
  tar -cf - -C "$BUNDLES" "${BUNDLE_FILES[@]}" -C "$WORK" answers.yaml \
    -C "$here" client.py scenario.sh |
    docker exec -i "$1" sh -c 'mkdir -p /root/e2e && tar -xf - -C /root/e2e'
}

remove_server() {
  docker rm -f "$1" >/dev/null 2>&1 || true
  docker volume rm "$1-docker" "$1-containerd" >/dev/null 2>&1 || true
}

build_systemd_image() {
  docker build --quiet --tag "$SYSTEMD_IMAGE" - >/dev/null <<EOF
FROM $SYSTEMD_SYSTEM
RUN apt-get update && apt-get install -y --no-install-recommends dbus systemd systemd-sysv
STOPSIGNAL SIGRTMIN+3
EOF
}

test_system() {
  local image="$1" name code=0
  local -a server=("$image" sleep infinity)
  name="fv-e2e-${image//[^a-z0-9]/-}"
  say ""
  say "##### $image"
  remove_server "$name"
  if [[ "$image" == "$SYSTEMD_SYSTEM" ]]; then
    build_systemd_image
    server=(--cgroupns private --tmpfs /run --tmpfs /run/lock "$SYSTEMD_IMAGE" /sbin/init)
  fi
  # Each server gets a fresh network namespace that it shares with the registry.
  docker restart "$REGISTRY_NAME" >/dev/null
  docker run -d --privileged --name "$name" --network "container:$REGISTRY_NAME" \
    --ulimit nofile=1024:1048576 \
    -v "$name-docker:/var/lib/docker" -v "$name-containerd:/var/lib/containerd" \
    "${server[@]}" >/dev/null
  copy_files "$name"
  docker exec "$name" bash /root/e2e/scenario.sh || code=$?
  if [[ "$KEEP" -eq 0 ]]; then
    remove_server "$name"
  else
    say "Kept $name; remove it with: docker rm -f $name"
  fi
  return "$code"
}

preflight_system() {
  local image="$1" expected output
  expected="System: ${image/:/ }"
  output="$(docker run --rm -i "$image" bash -c \
    'tar -xzf - -C /root && bash /root/framevory-1.0.0/install.sh --dry-run' \
    <"$BUNDLES/framevory-1.0.0.tar.gz" 2>&1)" || {
    say "$output"
    die "the dry run failed on $image"
  }
  [[ "$output" == *"$expected"* && "$output" == *"Dry run: nothing is changed"* ]] || {
    say "$output"
    die "the dry run on $image did not report the system"
  }
  say "ok   dry run on $image"
}

main() {
  parse_arguments "$@"
  mkdir -p "$WORK"
  start_registry
  if [[ "$BUILD" -eq 1 ]]; then
    build_bundles
  fi
  write_answers
  local image failed=()
  for image in "${PREFLIGHT_SYSTEMS[@]}"; do
    preflight_system "$image"
  done
  for image in "${SYSTEMS[@]}"; do
    test_system "$image" || failed+=("$image")
  done
  [[ "$KEEP" -eq 1 ]] || docker rm -f "$REGISTRY_NAME" >/dev/null
  [[ "${#failed[@]}" -eq 0 ]] || die "failed on: ${failed[*]}"
  say ""
  say "The installer passed on: ${SYSTEMS[*]}"
}

main "$@"
