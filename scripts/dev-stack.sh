#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose_dir="$repo_root/deploy/compose"

"$repo_root/scripts/generate-secrets.sh" "$compose_dir/secrets" > /dev/null

exec docker compose \
  --project-directory "$compose_dir" \
  --env-file "$compose_dir/dev.env" \
  --file "$compose_dir/compose.yaml" \
  --file "$compose_dir/compose.dev.yaml" \
  "$@"
