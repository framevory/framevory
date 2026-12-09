#!/usr/bin/env bash
# Audit the locked Python and web dependencies for known vulnerabilities.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "Python dependencies (uv.lock)"
tar -C "$repo_root" -cf - pyproject.toml uv.lock packages/backend/pyproject.toml \
  apps/api/pyproject.toml apps/worker/pyproject.toml \
  | docker run --rm -i python:3.13.18-slim sh -euc '
      mkdir /src && cd /src && tar -xf -
      pip install --quiet --disable-pip-version-check --root-user-action=ignore \
        uv==0.13.13 pip-audit==2.10.1
      uv export --frozen --all-packages --no-emit-workspace --format requirements.txt \
        --quiet --output-file /tmp/requirements.txt
      pip-audit --requirement /tmp/requirements.txt --disable-pip --strict \
        --progress-spinner off'

echo "Web dependencies (package-lock.json)"
tar -C "$repo_root/apps/web" -cf - package.json package-lock.json \
  | docker run --rm -i node:24.23.0-alpine sh -euc '
      mkdir /web && cd /web && tar -xf -
      npm audit --audit-level=low'
