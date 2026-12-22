#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
host_root="$(cd "$repo_root" && (pwd -W 2>/dev/null || pwd))"
# shellcheck source=scripts/tool-images.sh
source "$(dirname "${BASH_SOURCE[0]}")/tool-images.sh"
export MSYS_NO_PATHCONV=1

docker compose --file "$host_root/deploy/compose/compose.test.yaml" build --quiet tests
docker run --rm framevory/backend-dev:local python -m framevory_api.openapi \
  > "$repo_root/apps/web/src/lib/api/openapi.json"
docker run --rm \
  --volume "$host_root/apps/web:/web" \
  --volume framevory-web-node-modules:/web/node_modules \
  --workdir /web "$node_image" sh -c '
    set -e
    npm ci --no-audit --no-fund --loglevel=error
    npm run api:types
  '
