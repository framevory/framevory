#!/usr/bin/env bash
# Run shellcheck on every shell script of the repository.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && (pwd -W 2>/dev/null || pwd))"
export MSYS_NO_PATHCONV=1

docker run --rm -v "$repo_root:/mnt" -w /mnt koalaman/shellcheck:v0.10.0 -x -P deploy/install \
  scripts/*.sh deploy/install/install.sh deploy/install/framevory tests/e2e/installer/*.sh
echo "shellcheck: all scripts pass"
