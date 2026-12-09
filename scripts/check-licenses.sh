#!/usr/bin/env bash
# Check docs/third-party-licenses.md, or write it again with --write.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
compose_file="$repo_root/deploy/compose/compose.test.yaml"
inventory="docs/third-party-licenses.md"
export MSYS_NO_PATHCONV=1

compose() {
  docker compose --file "$compose_file" "$@"
}

run_inventory() {
  compose run --rm --no-deps -T tests sh -euc '
    uv export --frozen --no-dev --all-packages --no-emit-workspace --no-hashes \
      --format requirements.txt --quiet --output-file /tmp/requirements.txt
    python scripts/third-party-licenses.py --requirements /tmp/requirements.txt \
      --package-lock apps/web/package-lock.json "$@"
  ' -- "$@"
}

compose build --quiet tests
if [[ "${1:-}" == "--write" ]]; then
  run_inventory >"$repo_root/$inventory"
  echo "Wrote $inventory"
else
  run_inventory --check "$inventory"
  echo "$inventory is current"
fi
