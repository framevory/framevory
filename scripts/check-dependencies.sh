#!/usr/bin/env bash
# Audit the locked Python and web dependencies for known vulnerabilities.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=scripts/tool-images.sh
source "$(dirname "${BASH_SOURCE[0]}")/tool-images.sh"

# Accepted Python findings that have no fixed release. Remove a finding when a fix ships.
# CVE-2026-137940: crash in Pillow's ImageMath, which Framevory and its packages do not use.
readonly accepted=(CVE-2026-137940)

echo "Python dependencies (uv.lock)"
tar -C "$repo_root" -cf - pyproject.toml uv.lock packages/backend/pyproject.toml \
  apps/api/pyproject.toml apps/worker/pyproject.toml \
  | docker run --rm -i --env FRAMEVORY_UV="$uv_version" \
      --env FRAMEVORY_ACCEPTED="${accepted[*]/#/--ignore-vuln=}" "$python_image" sh -euc '
      mkdir /src && cd /src && tar -xf -
      pip install --quiet --disable-pip-version-check --root-user-action=ignore \
        "uv==$FRAMEVORY_UV" pip-audit==2.10.1
      uv export --frozen --all-packages --no-emit-workspace --format requirements.txt \
        --quiet --output-file /tmp/requirements.txt
      pip-audit --requirement /tmp/requirements.txt --disable-pip --strict \
        --progress-spinner off $FRAMEVORY_ACCEPTED'

echo "Web dependencies (package-lock.json)"
tar -C "$repo_root/apps/web" -cf - package.json package-lock.json \
  | docker run --rm -i "$node_image" sh -euc '
      mkdir /web && cd /web && tar -xf -
      npm audit --audit-level=low'
