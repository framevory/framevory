#!/usr/bin/env bash
# Build, push and sign a Framevory release bundle with every image pinned by digest.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repo_root
readonly compose_file="$repo_root/deploy/compose/compose.yaml"
readonly third_party=(POSTGRES REDIS RUSTFS RESTIC)

usage() {
  cat <<'EOF'
Usage: scripts/release-bundle.sh --version VERSION --registry PREFIX --key KEY [--out DIR]

  --version VERSION   Release version, for example 1.0.0
  --registry PREFIX   Image name prefix, for example ghcr.io/example/framevory
  --key KEY           Ed25519 private key (PEM) that signs SHA256SUMS
  --out DIR           Output folder (default: dist/release)
  --new-key KEY       Create an Ed25519 private key at KEY and stop
EOF
}

die() {
  printf 'error: %s\n' "$1" >&2
  exit "${2:-1}"
}

compose_default() {
  sed -n "s/.*\${FRAMEVORY_$1_IMAGE:-\([^}]*\)}.*/\1/p" "$compose_file" | head -n 1
}

pushed_digest() {
  local reference="$1" repository="${1%:*}"
  docker image inspect --format '{{range .RepoDigests}}{{println .}}{{end}}' "$reference" |
    grep -m 1 "^$repository@sha256:"
}

remote_digest() {
  local digest
  digest="$(docker buildx imagetools inspect --format '{{.Manifest.Digest}}' "$1")"
  [[ "$digest" == sha256:* ]] || die "no digest for $1"
  printf '%s@%s\n' "$1" "$digest"
}

build_and_push() {
  local name="$1" dockerfile="$2" reference="$registry/$1:$version"
  shift 2
  docker build --file "$repo_root/deploy/docker/$dockerfile" --tag "$reference" "$@" "$repo_root" >&2
  docker push --quiet "$reference" >&2
  pushed_digest "$reference" || die "the registry did not report a digest for $reference"
}

main() {
  local version="" registry="" key="" out="$repo_root/dist/release"
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --version) version="${2:?}"; shift ;;
      --registry) registry="${2:?}"; shift ;;
      --key) key="${2:?}"; shift ;;
      --out) out="${2:?}"; shift ;;
      --new-key)
        [[ ! -e "${2:?}" ]] || die "$2 exists already"
        (umask 077 && openssl genpkey -algorithm ed25519 -out "$2")
        echo "Created $2; keep it offline and private"
        exit 0
        ;;
      -h | --help) usage; exit 0 ;;
      *) usage >&2; die "unknown option: $1" 2 ;;
    esac
    shift
  done
  [[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$ ]] || die "--version must look like 1.2.3" 2
  [[ -n "$registry" ]] || die "--registry is required" 2
  [[ -f "$key" ]] || die "--key must name the private signing key" 2

  local bundle="$out/framevory-$version" backend web name
  rm -rf -- "${bundle:?}" "$bundle.tar.gz"
  mkdir -p "$bundle"
  backend="$(build_and_push backend backend.Dockerfile --target runtime)"
  web="$(build_and_push web web.Dockerfile)"
  {
    printf 'FRAMEVORY_VERSION=%s\n' "$version"
    printf 'FRAMEVORY_BACKEND_IMAGE=%s\n' "$backend"
    printf 'FRAMEVORY_WEB_IMAGE=%s\n' "$web"
    for name in "${third_party[@]}"; do
      printf 'FRAMEVORY_%s_IMAGE=%s\n' "$name" "$(remote_digest "$(compose_default "$name")")"
    done
  } >"$bundle/release.env"

  install -m 0755 "$repo_root/deploy/install/install.sh" "$repo_root/deploy/install/framevory" "$bundle/"
  install -m 0644 "$compose_file" "$bundle/compose.yaml"
  openssl pkey -in "$key" -pubout -out "$bundle/release-key.pub"
  (
    cd "$bundle"
    sha256sum install.sh framevory compose.yaml release.env release-key.pub >SHA256SUMS
    openssl pkeyutl -sign -inkey "$key" -rawin -in SHA256SUMS -out SHA256SUMS.sig
  )
  tar -C "$out" --owner=0 --group=0 --numeric-owner -czf "$bundle.tar.gz" "framevory-$version"
  echo "Bundle: $bundle.tar.gz"
  cat "$bundle/release.env"
}

main "$@"
