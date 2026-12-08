#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
host_root="$(cd "$repo_root" && (pwd -W 2>/dev/null || pwd))"
image="framevory/backend-dev:local"

export MSYS_NO_PATHCONV=1
docker build --quiet --target dev --tag "$image" \
  --file "$host_root/deploy/docker/backend.Dockerfile" "$host_root" > /dev/null
docker run --rm --volume "$host_root:/app" --workdir /app "$image" sh -c '
  set -e
  ruff check .
  ruff format --check .
  mypy packages/backend/src apps/api/src apps/worker/src tests
  pytest -q "$@"
' -- "$@"
