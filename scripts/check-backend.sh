#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
compose_file="$repo_root/deploy/compose/compose.test.yaml"
export MSYS_NO_PATHCONV=1

compose() {
  docker compose --file "$compose_file" "$@"
}

trap 'compose down --volumes --remove-orphans > /dev/null 2>&1' EXIT

compose build --quiet tests
compose run --rm tests sh -c '
  set -e
  ruff check .
  ruff format --check .
  mypy packages/backend/src apps/api/src apps/worker/src tests
  python -m framevory_api.openapi | diff -q - apps/web/src/lib/api/openapi.json     || { echo "OpenAPI document is stale: run scripts/generate-api-types.sh"; exit 1; }
  pytest -q "$@"
' -- "$@"
