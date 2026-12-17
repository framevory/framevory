#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
export MSYS_NO_PATHCONV=1

docker compose --file "$repo_root/deploy/compose/compose.test.yaml" build --quiet tests
docker run --rm --volume "$repo_root:/app" --workdir /app framevory/backend-dev:local \
  sh -c 'ruff format . && ruff check --fix .'
