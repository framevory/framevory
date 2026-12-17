#!/usr/bin/env bash
# Install, operate and update Framevory on a test server; run.sh starts it as root.
set -euo pipefail

readonly E2E=/root/e2e
readonly ADMIN_EMAIL="admin@e2e.test"
readonly INSTALL_DIR=/opt/framevory

step() { printf '\n=== %s\n' "$1"; }
pass() { printf 'ok   %s\n' "$1"; }

fail() {
  printf 'FAIL %s\n' "$1" >&2
  exit 1
}

expect_failure() {
  local message="$1" output
  shift
  if output="$("$@" 2>&1)"; then
    printf '%s\n' "$output" >&2
    fail "'$*' did not fail"
  fi
  if [[ "$output" != *"$message"* ]]; then
    printf '%s\n' "$output" >&2
    fail "'$*' did not say: $message"
  fi
  pass "'$*' refused: $message"
}

expect_version() {
  [[ "$(framevory version)" == "$1" ]] || fail "the installed version is not $1"
  pass "Framevory $1 is installed"
}

expect_healthy() {
  curl -fsS --retry 10 --retry-delay 3 --retry-all-errors http://localhost/api/v1/health |
    grep -q '"status":"ok"' || fail "the API does not answer through Caddy"
  pass "the API answers through Caddy"
}

seed() {
  local output
  output="$(client seed)"
  read -r "$1" "$2" <<<"$output"
  pass "uploaded asset ${!1}"
}

client() {
  E2E_EMAIL="$ADMIN_EMAIL" E2E_PASSWORD="$(cat /root/admin-password)" \
    framevory compose exec -T -e E2E_EMAIL -e E2E_PASSWORD api python - "$@" <"$E2E/client.py"
}

settings_digest() {
  (cd "$INSTALL_DIR" && cat secrets/* .env | sha256sum)
}

prepare_cgroups() {
  # Docker in Docker on cgroup v2 needs the root group free of processes.
  if [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
    mkdir -p /sys/fs/cgroup/init
    xargs -rn1 </sys/fs/cgroup/cgroup.procs >/sys/fs/cgroup/init/cgroup.procs 2>/dev/null || true
    sed -e 's/ / +/g' -e 's/^/+/' </sys/fs/cgroup/cgroup.controllers \
      >/sys/fs/cgroup/cgroup.subtree_control
  fi
}

prepare_server() {
  head -c 24 /dev/urandom | base64 | tr -d '/+=' >/root/admin-password
  chmod 0600 /root/admin-password
  install -d -m 0755 /srv/photos
  printf 'not a photo\n' >/srv/photos/readme.txt
  local version
  for version in 1.0.0 1.1.0; do
    tar -xzf "$E2E/framevory-$version.tar.gz" -C /root
  done
}

main() {
  local asset_one sha_one asset_two sha_two before

  step "install 1.0.0 with its dependencies"
  prepare_cgroups
  prepare_server
  bash /root/framevory-1.0.0/install.sh --mode unattended --config "$E2E/answers.yaml" \
    --install-dependencies --yes
  expect_version 1.0.0
  expect_healthy
  [[ -f "$INSTALL_DIR/state/setup-done" ]] || fail "the first administrator was not created"
  pass "the first administrator exists"
  seed asset_one sha_one

  step "a second run keeps data and settings"
  before="$(settings_digest)"
  bash /root/framevory-1.0.0/install.sh --mode unattended --config "$E2E/answers.yaml" --yes
  [[ "$(settings_digest)" == "$before" ]] || fail "the second run changed secrets or .env"
  pass "secrets and .env are unchanged"
  client check "$asset_one" "$sha_one"

  step "backup, list and drill"
  framevory backup run
  framevory backup list | grep -q framevory || fail "no snapshot in the list"
  pass "the snapshot is listed"
  framevory backup drill | tee /tmp/drill.log
  grep -q "The restore drill passed" /tmp/drill.log || fail "the drill did not pass"
  grep -Eq "^assets [1-9]" /tmp/drill.log || fail "the drill database does not hold the asset"
  grep -Eq "^Row-level security: [1-9]" /tmp/drill.log || fail "the drill lost row-level security"
  pass "the drill restored the database"

  step "restore removes later changes"
  seed asset_two sha_two
  client check "$asset_two" "$sha_two"
  framevory restore latest --confirm
  expect_healthy
  client check "$asset_one" "$sha_one"
  client missing "$asset_two"
  client isolated "$asset_one"

  step "signed update to 1.1.0"
  framevory update "$E2E/framevory-1.1.0.tar.gz"
  expect_version 1.1.0
  expect_healthy
  client check "$asset_one" "$sha_one"

  step "refused and failed updates"
  expect_failure "signature is not valid" framevory update "$E2E/framevory-1.3.0.tar.gz"
  expect_failure "is installed already" framevory update "$E2E/framevory-1.1.0.tar.gz"
  expect_failure "Framevory 1.1.0 is running again" framevory update "$E2E/framevory-1.2.0.tar.gz"
  expect_version 1.1.0
  expect_healthy
  client check "$asset_one" "$sha_one"
  framevory doctor

  step "uninstall keeps data"
  framevory uninstall
  [[ -z "$(docker ps -q)" ]] || fail "containers still run"
  [[ ! -e /usr/local/bin/framevory ]] || fail "the framevory command is still there"
  docker volume inspect framevory_postgres_data >/dev/null || fail "the database volume is gone"
  [[ -s "$INSTALL_DIR/secrets/db_owner_password" ]] || fail "the secrets are gone"
  pass "volumes, settings and secrets are kept"
  bash /root/framevory-1.1.0/install.sh --mode unattended --config "$E2E/answers.yaml" --yes
  expect_version 1.1.0
  client check "$asset_one" "$sha_one"

  step "all checks passed"
}

main "$@"
