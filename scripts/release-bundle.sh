#!/usr/bin/env bash
# Build, push and sign a release bundle with pinned images, SBOMs and source archives.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repo_root
readonly compose_file="$repo_root/deploy/compose/compose.yaml"
readonly published_key="$repo_root/deploy/release-key.pub"
readonly third_party=(POSTGRES REDIS RUSTFS RESTIC)

usage() {
  cat <<'EOF'
Usage: scripts/release-bundle.sh --version VERSION --registry PREFIX --key KEY [--out DIR]
                                  [--source-url URL] [--source-link URL] [--allow-dirty]
                                  [--allow-other-key]

  --version VERSION   Release version, for example 1.0.0
  --registry PREFIX   Image name prefix, for example ghcr.io/framevory
  --key KEY           Ed25519 private key (PEM) that signs SHA256SUMS
  --out DIR           Output folder (default: dist/release)
  --source-url URL    Source repository, written to the image labels; 'framevory update'
                      downloads new versions from its releases
  --source-link URL   Page with the source code of this version, shown in the web app
                      (default: --source-url)
  --allow-dirty       Accept uncommitted changes (tests only)
  --allow-other-key   Accept a key other than deploy/release-key.pub (tests only)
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

build_image() {
  local dockerfile="$2" reference="$registry/$1:$version"
  shift 2
  docker build --file "$repo_root/deploy/docker/$dockerfile" --tag "$reference" "${labels[@]}" "$@" \
    "$repo_root" >&2
}

push_image() {
  # Retry: a first push to a new ghcr.io package can report "unknown blob" until
  # the registry registers the uploaded blobs; the next attempt then succeeds.
  local reference="$registry/$1:$version" attempt digest=""
  for attempt in 1 2 3 4; do
    if docker push --quiet "$reference" >&2 && digest="$(pushed_digest "$reference")"; then
      printf '%s\n' "$digest"
      return 0
    fi
    [[ "$attempt" -eq 4 ]] || sleep $((attempt * 3))
  done
  die "the registry did not report a digest for $reference"
}

debian_packages() {
  local container
  container="$(docker create "$1")"
  docker cp "$container:/var/lib/dpkg/status.d" - | tar -xO |
    awk 'function show() {if (p) print p, v, (s ? s : p)}
      /^Package:/ {show(); p = $2; v = s = ""} /^Version:/ {v = $2} /^Source:/ {s = $2}
      END {show()}' |
    sort
  docker rm --force "$container" >/dev/null
}

third_party_sources() {
  local name="framevory-$version-third-party-sources"
  local dir="$out/$name"
  rm -rf -- "${dir:?}" "$dir.tar"
  "$repo_root/scripts/third-party.sh" sources "$dir" >&2
  install -m 0644 "$repo_root/third_party/manifest.toml" "$dir/manifest.toml"
  install -m 0644 "$repo_root/third_party/SOURCES.md" "$dir/README.md"
  docker run --rm --entrypoint dpkg-query "$registry/backend:$version" \
    --show --showformat '${Package} ${Version} ${source:Package}\n' |
    sort >"$dir/debian-packages-backend.txt"
  debian_packages "$registry/web:$version" >"$dir/debian-packages-web.txt"
  (cd "$out" && tar --owner=0 --group=0 --numeric-owner -cf "$name.tar" "$name")
  rm -rf -- "${dir:?}"
}

main() {
  local version="" registry="" key="" out="$repo_root/dist/release" source_url="" dirty=false
  local source_link=""
  local other_key=false
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --version) version="${2:?}"; shift ;;
      --registry) registry="${2:?}"; shift ;;
      --key) key="${2:?}"; shift ;;
      --out) out="${2:?}"; shift ;;
      --source-url) source_url="${2:?}"; shift ;;
      --source-link) source_link="${2:?}"; shift ;;
      --allow-dirty) dirty=true ;;
      --allow-other-key) other_key=true ;;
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
  [[ "$dirty" == true || -z "$(git -C "$repo_root" status --porcelain)" ]] ||
    die "commit or remove every change first: the source archive and images use HEAD"
  local public
  public="$(openssl pkey -in "$key" -pubout | tr -d '\r')"
  [[ "$other_key" == true || "$public" == "$(<"$published_key")" ]] ||
    die "--key does not belong to deploy/release-key.pub"

  local -a labels=(
    --label "org.opencontainers.image.version=$version"
    --label "org.opencontainers.image.revision=$(git -C "$repo_root" rev-parse HEAD)"
    --label "org.opencontainers.image.licenses=AGPL-3.0-only"
  )
  [[ -z "$source_url" ]] || labels+=(--label "org.opencontainers.image.source=$source_url")
  source_link="${source_link:-$source_url}"
  local -a source_arg=()
  [[ -z "$source_link" ]] || source_arg=(--build-arg "FRAMEVORY_SOURCE_URL=$source_link")

  local bundle="$out/framevory-$version" backend web name
  rm -rf -- "${bundle:?}" "$bundle.tar.gz"
  mkdir -p "$bundle"
  build_image backend backend.Dockerfile --target runtime "${source_arg[@]}"
  build_image web web.Dockerfile
  "$repo_root/scripts/third-party.sh" check "$registry/backend:$version" "$registry/web:$version" >&2
  third_party_sources
  backend="$(push_image backend)"
  web="$(push_image web)"
  {
    printf 'FRAMEVORY_VERSION=%s\n' "$version"
    [[ -z "$source_url" ]] || printf 'FRAMEVORY_RELEASE_URL=%s/releases/download\n' "$source_url"
    printf 'FRAMEVORY_BACKEND_IMAGE=%s\n' "$backend"
    printf 'FRAMEVORY_WEB_IMAGE=%s\n' "$web"
    for name in "${third_party[@]}"; do
      printf 'FRAMEVORY_%s_IMAGE=%s\n' "$name" "$(remote_digest "$(compose_default "$name")")"
    done
  } >"$bundle/release.env"

  install -m 0755 "$repo_root/deploy/install/install.sh" "$repo_root/deploy/install/framevory" "$bundle/"
  install -m 0644 "$compose_file" "$bundle/compose.yaml"
  install -m 0644 "$repo_root/LICENSE" "$bundle/LICENSE"
  install -m 0644 "$repo_root/docs/third-party-licenses.md" "$bundle/THIRD-PARTY-LICENSES.md"
  "$repo_root/scripts/generate-sbom.sh" "$bundle" >&2
  printf '%s\n' "$public" >"$bundle/release-key.pub"
  (
    cd "$bundle"
    sha256sum install.sh framevory compose.yaml release.env release-key.pub LICENSE \
      THIRD-PARTY-LICENSES.md sbom-python.cdx.json sbom-web.cdx.json >SHA256SUMS
    openssl pkeyutl -sign -inkey "$key" -rawin -in SHA256SUMS -out SHA256SUMS.sig
  )
  (cd "$out" && tar --owner=0 --group=0 --numeric-owner -czf "framevory-$version.tar.gz" "framevory-$version")
  git -C "$repo_root" archive --format=tar.gz --prefix="framevory-$version-source/" \
    --output="$out/framevory-$version-source.tar.gz" HEAD
  echo "Bundle: $bundle.tar.gz"
  echo "Source: $out/framevory-$version-source.tar.gz"
  echo "Third-party sources: $out/framevory-$version-third-party-sources.tar"
  cat "$bundle/release.env"
}

main "$@"
