#!/usr/bin/env bash
# Write CycloneDX SBOMs of the locked Python and web runtime dependencies into a folder.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly repo_root
# shellcheck source=scripts/tool-images.sh
source "$(dirname "${BASH_SOURCE[0]}")/tool-images.sh"

if [[ $# -ne 1 ]]; then
  echo "Usage: scripts/generate-sbom.sh OUT_DIR" >&2
  exit 2
fi
out="$1"
mkdir -p "$out"

tar -C "$repo_root" -cf - pyproject.toml uv.lock packages/backend/pyproject.toml \
  apps/api/pyproject.toml apps/worker/pyproject.toml \
  | docker run --rm -i --env FRAMEVORY_UV="$uv_version" "$python_image" sh -euc '
      mkdir /src && cd /src && tar -xf -
      pip install --quiet --disable-pip-version-check --root-user-action=ignore "uv==$FRAMEVORY_UV"
      uv export --frozen --no-dev --all-packages --format cyclonedx1.5 --quiet' \
  >"$out/sbom-python.cdx.json"

tar -C "$repo_root/apps/web" -cf - package.json package-lock.json \
  | docker run --rm -i "$node_image" sh -euc '
      mkdir /web && cd /web && tar -xf -
      npm sbom --sbom-format cyclonedx --omit dev --package-lock-only' \
  >"$out/sbom-web.cdx.json"

echo "Wrote $out/sbom-python.cdx.json and $out/sbom-web.cdx.json"
