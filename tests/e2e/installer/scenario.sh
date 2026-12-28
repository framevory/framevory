#!/usr/bin/env bash
# Install, operate and update Framevory on a test server; run.sh starts it as root.
set -euo pipefail

readonly E2E=/root/e2e
readonly ADMIN_EMAIL="admin@e2e.test"
readonly INSTALL_DIR=/opt/framevory
readonly RELEASES="$E2E/releases"
readonly RELEASE_PORT=8098
readonly UPDATE_ATTEMPTS=120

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

have_systemd() { [[ -d /run/systemd/system ]]; }

prepare_cgroups() {
  # Docker in Docker on cgroup v2 needs the root group free of processes; systemd sees to it.
  if ! have_systemd && [[ -f /sys/fs/cgroup/cgroup.controllers ]]; then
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

start_release_server() {
  local image address
  mkdir -p "$RELEASES"
  image="$(sed -n 's/^FRAMEVORY_BACKEND_IMAGE=//p' "$INSTALL_DIR/release/release.env")"
  docker run -d --name releases --network host -v "$RELEASES:/releases:ro" \
    --entrypoint python "$image" -m http.server "$RELEASE_PORT" --directory /releases >/dev/null
  address="$(ip -4 route get 1.1.1.1 | sed -n 's/.* src \([0-9.]*\).*/\1/p')"
  printf '\nupdates:\n  releases_url: http://%s:%s/releases.json\n' "$address" "$RELEASE_PORT" \
    >>"$INSTALL_DIR/framevory.yaml"
  framevory compose restart api worker >/dev/null 2>&1
  expect_healthy
}

offer_bundle() {
  mkdir -p "$RELEASES/releases/download/v$1"
  cp "$E2E/framevory-$1.tar.gz" "$RELEASES/releases/download/v$1/"
}

announce() {
  # The scheduler looks for a new version at its start when no earlier check is stored.
  offer_bundle "$1"
  printf '[{"tag_name":"v%s","body":"- A test version.","assets":[{"name":"%s"}]}]\n' \
    "$1" "framevory-$1.tar.gz" >"$RELEASES/releases.json"
  framevory compose exec -T postgres \
    psql -U framevory_owner -d framevory -qc 'DELETE FROM update_release'
  framevory compose restart scheduler >/dev/null 2>&1
  client available "$1"
}

in_scheduler() { framevory compose exec -T scheduler sh -c "$1"; }

expect_ignored() {
  local attempt request="$INSTALL_DIR/state/update/in/request"
  for attempt in $(seq 1 20); do
    [[ -e "$request" || -L "$request" ]] || break
    sleep 1
  done
  [[ "$attempt" -lt 20 ]] || fail "the server did not take the request: $1"
  sleep 2
  [[ ! -e "$INSTALL_DIR/state/update/out/status.json" ]] || fail "the server accepted: $1"
  systemctl is-active --quiet framevory-update.path || fail "the update button stopped after: $1"
  pass "the server ignores $1"
}

expect_update_end() {
  local attempt progress=""
  for attempt in $(seq 1 "$UPDATE_ATTEMPTS"); do
    progress="$(curl -fsS http://localhost/update-progress.json 2>/dev/null || true)"
    if [[ "$progress" == "$1" ]]; then
      pass "the update ended with $1 after $((attempt * 5)) seconds or less"
      return 0
    fi
    sleep 5
  done
  journalctl --no-pager -u framevory-update.service | tail -n 60 >&2
  fail "the update did not end with $1 but with: $progress"
}

test_update_button() {
  local asset="$1" sha="$2" secret
  framevory update-button on
  systemctl is-active --quiet framevory-update.path || fail "the update button is not active"
  start_release_server

  step "the server refuses requests that are not correct"
  in_scheduler "echo '1.1.0;touch /root/taken button' >/run/framevory/update/in/request"
  expect_ignored "a request with a command"
  [[ ! -e /root/taken ]] || fail "the server ran a part of the request"
  secret="$(sha256sum /root/admin-password)"
  in_scheduler "ln -s /root/admin-password /run/framevory/update/in/request"
  expect_ignored "a link"
  [[ "$(sha256sum /root/admin-password)" == "$secret" ]] || fail "the target of the link changed"
  offer_bundle 1.3.0
  in_scheduler "echo '1.3.0 button $(cat /proc/sys/kernel/random/uuid)' \
    >/run/framevory/update/in/request"
  expect_update_end '{"state":"failed","step":"verify"}'
  expect_version 1.0.0

  step "the button installs 1.1.0"
  announce 1.1.0
  client start 1.1.0
  expect_update_end '{"state":"succeeded","step":"done"}'
  expect_version 1.1.0
  expect_healthy
  client updated 1.1.0 button succeeded "done"
  client check "$asset" "$sha"

  step "an automatic update that fails goes back and stops the next ones"
  announce 1.2.0
  # The automatic update starts in the hour that the client selects.
  [[ "$(date +%M)" != 59 ]] || sleep 60
  client automatic
  expect_update_end '{"state":"failed","step":"start"}'
  expect_version 1.1.0
  expect_healthy
  client updated 1.2.0 automatic failed start
  sleep 10
  client stopped 1.2.0
  client check "$asset" "$sha"
  docker rm -f releases >/dev/null
}

test_update_command() {
  local asset="$1" sha="$2"
  expect_failure "needs systemd" framevory update-button on
  framevory update "$E2E/framevory-1.1.0.tar.gz"
  expect_version 1.1.0
  expect_healthy
  client check "$asset" "$sha"
  expect_failure "Framevory 1.1.0 is running again" framevory update "$E2E/framevory-1.2.0.tar.gz"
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

  step "signed updates"
  if have_systemd; then
    test_update_button "$asset_one" "$sha_one"
  else
    test_update_command "$asset_one" "$sha_one"
  fi

  step "refused updates"
  expect_failure "signature is not valid" framevory update "$E2E/framevory-1.3.0.tar.gz"
  expect_failure "is installed already" framevory update "$E2E/framevory-1.1.0.tar.gz"
  expect_version 1.1.0
  expect_healthy
  client check "$asset_one" "$sha_one"
  framevory doctor

  step "uninstall keeps data"
  framevory uninstall
  [[ -z "$(docker ps -q)" ]] || fail "containers still run"
  [[ ! -e /usr/local/bin/framevory ]] || fail "the framevory command is still there"
  [[ ! -e /etc/systemd/system/framevory-update.path ]] || fail "the update button is still there"
  docker volume inspect framevory_postgres_data >/dev/null || fail "the database volume is gone"
  [[ -s "$INSTALL_DIR/secrets/db_owner_password" ]] || fail "the secrets are gone"
  pass "volumes, settings and secrets are kept"
  bash /root/framevory-1.1.0/install.sh --mode unattended --config "$E2E/answers.yaml" --yes
  expect_version 1.1.0
  client check "$asset_one" "$sha_one"

  step "all checks passed"
}

main "$@"
