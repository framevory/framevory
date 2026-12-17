#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
host_root="$(cd "$repo_root" && (pwd -W 2>/dev/null || pwd))"

export MSYS_NO_PATHCONV=1
docker run --rm \
  --volume "$host_root/apps/web:/web" \
  --volume framevory-web-node-modules:/web/node_modules \
  --workdir /web node:24.23.0-alpine sh -c '
    set -e
    npm ci --no-audit --no-fund --loglevel=error
    npm run api:check
    npm run lint
    npm run format:check
    npm test
    npm run build
  '
