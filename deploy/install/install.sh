#!/usr/bin/env bash
# Install or reconfigure Framevory from this signed release bundle.
set -euo pipefail

BUNDLE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
readonly BUNDLE_DIR
readonly MIN_DOCKER=24.0
readonly MIN_COMPOSE=2.20
readonly GIB_KIB=$((1024 * 1024))
readonly EXIT_ENGINE_CANCELLED=4
readonly DOCKER_START_ATTEMPTS=30
readonly STEPS="preflight dependencies files images configuration folders start admin timer summary"

MODE="terminal"
ANSWERS=""
TARGET_DIR="/opt/framevory"
DRY_RUN=0
ASSUME_YES=0
INSTALL_DEPENDENCIES=0
ALLOW_UNSUPPORTED_OS=0
WEB_BIND="127.0.0.1"
WEB_PORT=8099
MISSING_PACKAGES=()
NEEDS_DOCKER=0

FRAMEVORY_DIR="$TARGET_DIR"
# shellcheck source=framevory
source "$BUNDLE_DIR/framevory"

usage() {
  cat <<'EOF'
Usage: install.sh [OPTIONS]

Install Framevory with Docker Compose, or change the settings of an installation.

Options:
  --mode terminal|web|unattended  How to answer the questions (default: terminal)
  --config PATH                   Answers file; required for unattended mode
  --dir PATH                      Installation folder (default: /opt/framevory)
  --dry-run                       Run the checks and print the planned commands only
  --yes                           Answer yes to questions that change nothing destructive
  --install-dependencies          Allow installing Docker and tools in unattended mode
  --allow-unsupported-os          Continue on an operating system that is not supported
  --web-bind ADDRESS              Address of the web setup page (default: 127.0.0.1)
  --web-port PORT                 Port of the web setup page (default: 8099)
  --version                       Print the version of this bundle
  --help                          Show this help
EOF
}

parse_arguments() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --mode) MODE="${2:?--mode needs a value}"; shift ;;
      --config) ANSWERS="${2:?--config needs a value}"; shift ;;
      --dir) TARGET_DIR="${2:?--dir needs a value}"; shift ;;
      --dry-run) DRY_RUN=1 ;;
      --yes) ASSUME_YES=1 ;;
      --install-dependencies) INSTALL_DEPENDENCIES=1 ;;
      --allow-unsupported-os) ALLOW_UNSUPPORTED_OS=1 ;;
      --web-bind) WEB_BIND="${2:?--web-bind needs a value}"; shift ;;
      --web-port) WEB_PORT="${2:?--web-port needs a value}"; shift ;;
      --version) bundle_version "$BUNDLE_DIR"; exit 0 ;;
      -h | --help) usage; exit 0 ;;
      *) usage >&2; die "unknown option: $1" 2 ;;
    esac
    shift
  done
  case "$MODE" in
    terminal | web | unattended) ;;
    *) die "--mode must be terminal, web or unattended" 2 ;;
  esac
  if [[ "$MODE" == "unattended" ]]; then
    [[ -n "$ANSWERS" ]] || die "unattended mode needs --config PATH" 2
    [[ -f "$ANSWERS" ]] || die "the answers file $ANSWERS does not exist" 2
    ANSWERS="$(readlink -f "$ANSWERS")"
  fi
  [[ "$WEB_PORT" =~ ^[0-9]+$ ]] || die "--web-port must be a number" 2
  [[ "$TARGET_DIR" == /* && "$TARGET_DIR" != "/" ]] || die "--dir must be an absolute folder" 2
  FRAMEVORY_DIR="${TARGET_DIR%/}"
}

# --- helpers ---------------------------------------------------------------

step() {
  say ""
  say "== $1"
  if [[ "$DRY_RUN" -eq 0 && -d "$FRAMEVORY_DIR/state" ]]; then
    printf '%s %s\n' "$(date -u +%FT%TZ)" "$1" >>"$FRAMEVORY_DIR/state/install-progress"
  fi
}

run() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf '+ %s\n' "$*"
  else
    "$@"
  fi
}

ask_yes() {
  local question="$1" default="$2" answer
  if [[ "$ASSUME_YES" -eq 1 ]]; then
    say "$question yes (--yes)"
    return 0
  fi
  if [[ ! -t 0 ]]; then
    [[ "$default" == "yes" ]]
    return
  fi
  read -r -p "$question [$([[ "$default" == "yes" ]] && echo Y/n || echo y/N)] " answer
  answer="${answer:-$default}"
  [[ "$answer" =~ ^[Yy] ]]
}

version_at_least() { ! version_lt "$1" "$2"; }

os_value() {
  [[ -r /etc/os-release ]] || return 0
  sed -n "s/^$1=//p" /etc/os-release | tr -d '"' | tail -n 1
}

memory_kib() { awk '/^MemTotal:/ {print $2}' /proc/meminfo; }

kib_free() {
  local path="$1"
  while [[ ! -e "$path" ]]; do path="$(dirname "$path")"; done
  df -Pk "$path" | awk 'NR == 2 {print $4}'
}

check_space() {
  local label="$1" path="$2" free
  free="$(kib_free "$path")"
  if [[ "$free" -lt $((20 * GIB_KIB)) ]]; then
    die "$label has $((free / GIB_KIB)) GiB free; Framevory needs at least 20 GiB"
  elif [[ "$free" -lt $((100 * GIB_KIB)) ]]; then
    warn "$label has $((free / GIB_KIB)) GiB free; 100 GiB or more is recommended for media"
  fi
}

backend_image() { sed -n 's/^FRAMEVORY_BACKEND_IMAGE=//p' "$BUNDLE_DIR/release.env" | tail -n 1; }

# --- preflight -------------------------------------------------------------

preflight_system() {
  [[ "$(id -u)" -eq 0 || "$DRY_RUN" -eq 1 ]] || die "run install.sh as root, for example with sudo"
  local id version memory cpus
  id="$(os_value ID)"
  version="$(os_value VERSION_ID)"
  case "$id $version" in
    "ubuntu 22.04" | "ubuntu 24.04" | "debian 12" | "debian 13") say "System: $id $version" ;;
    *)
      [[ "$ALLOW_UNSUPPORTED_OS" -eq 1 ]] ||
        die "$id $version is not supported; use Ubuntu 22.04 or 24.04, or Debian 12 or 13 (or --allow-unsupported-os)"
      warn "$id $version is not supported; continuing because of --allow-unsupported-os"
      ;;
  esac
  [[ "$(uname -m)" == "x86_64" ]] || die "Framevory needs an x86_64 processor"
  memory="$(memory_kib)"
  # A machine sold with 4 GiB reports a little less.
  if [[ "$memory" -lt $((3584 * 1024)) ]]; then
    die "Framevory needs at least 4 GiB of memory"
  elif [[ "$memory" -lt $((7680 * 1024)) ]]; then
    warn "less than 8 GiB of memory; indexing large libraries is slow"
  fi
  cpus="$(nproc)"
  [[ "$cpus" -ge 4 ]] || warn "fewer than 4 processor cores; indexing is slow"
  check_space "The installation folder" "$FRAMEVORY_DIR"
}

preflight_docker() {
  NEEDS_DOCKER=0
  if ! command -v docker >/dev/null 2>&1; then
    NEEDS_DOCKER=1
    say "Docker: not installed"
    return 0
  fi
  local server compose_version root
  if ! server="$(docker_version)"; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      say "Docker: installed, not running"
      run_docker_service
      return 0
    fi
    start_docker
    server="$(docker_version)"
  fi
  version_at_least "$server" "$MIN_DOCKER" || die "Docker $server is too old; Framevory needs $MIN_DOCKER or later"
  compose_version="$(docker compose version --short 2>/dev/null)" ||
    die "the Docker Compose plugin is missing; install docker-compose-plugin"
  compose_version="${compose_version#v}"
  version_at_least "$compose_version" "$MIN_COMPOSE" ||
    die "Docker Compose $compose_version is too old; Framevory needs $MIN_COMPOSE or later"
  say "Docker: $server, Compose: $compose_version"
  root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)"
  check_space "The Docker folder" "$root"
  if docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -q nvidia; then
    say "NVIDIA runtime: present (optional)"
  else
    say "NVIDIA runtime: absent (optional; Framevory runs without a GPU)"
  fi
}

preflight_tools() {
  MISSING_PACKAGES=()
  local tool package
  for tool in curl:curl openssl:openssl tar:tar sha256sum:coreutils ss:iproute2; do
    package="${tool#*:}"
    command -v "${tool%%:*}" >/dev/null 2>&1 || MISSING_PACKAGES+=("$package")
  done
  if [[ "${#MISSING_PACKAGES[@]}" -gt 0 ]]; then
    say "Missing tools: ${MISSING_PACKAGES[*]}"
  fi
}

# --- dependencies ----------------------------------------------------------

run_docker_service() {
  if have_systemd; then
    run systemctl enable --now docker
  else
    run service docker start
  fi
}

docker_version() { docker version --format '{{.Server.Version}}' 2>/dev/null; }

start_docker() {
  local attempt
  run_docker_service || die "Docker does not start; see its service log"
  for attempt in $(seq 1 "$DOCKER_START_ATTEMPTS"); do
    docker_version >/dev/null && return 0
    sleep 2
  done
  die "Docker started but does not answer; see its service log"
}

dependency_commands() {
  local id codename arch
  id="$(os_value ID)"
  codename="$(os_value VERSION_CODENAME)"
  arch="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
  printf '%s\n' "apt-get update"
  printf '%s\n' "apt-get install -y ca-certificates ${MISSING_PACKAGES[*]}"
  if [[ "$NEEDS_DOCKER" -eq 1 ]]; then
    printf '%s\n' \
      "install -m 0755 -d /etc/apt/keyrings" \
      "curl -fsSL https://download.docker.com/linux/$id/gpg -o /etc/apt/keyrings/docker.asc" \
      "chmod a+r /etc/apt/keyrings/docker.asc" \
      "echo 'deb [arch=$arch signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$id $codename stable' > /etc/apt/sources.list.d/docker.list" \
      "apt-get update" \
      "apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin"
  fi
}

install_dependencies() {
  if [[ "$NEEDS_DOCKER" -eq 0 && "${#MISSING_PACKAGES[@]}" -eq 0 ]]; then
    say "Nothing to install"
    return 0
  fi
  [[ "$NEEDS_DOCKER" -eq 1 ]] && MISSING_PACKAGES+=(curl)
  local commands
  commands="$(dependency_commands)"
  say "These commands install the missing software from the Debian or Ubuntu"
  say "repositories and Docker's apt repository:"
  printf '  %s\n' "${commands//$'\n'/$'\n'  }"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    return 0
  fi
  if [[ "$MODE" == "unattended" ]]; then
    [[ "$INSTALL_DEPENDENCIES" -eq 1 ]] ||
      die "missing software; run again with --install-dependencies to allow the installation"
  elif [[ "$INSTALL_DEPENDENCIES" -ne 1 ]]; then
    ask_yes "Run these commands now?" no || die "install the missing software, then run install.sh again"
  fi
  DEBIAN_FRONTEND=noninteractive bash -euo pipefail -c "$commands"
  if [[ "$NEEDS_DOCKER" -eq 1 ]]; then
    start_docker
  fi
  preflight_docker
  [[ "$NEEDS_DOCKER" -eq 0 ]] || die "Docker does not answer after the installation"
}

# --- files -----------------------------------------------------------------

check_installed_release() {
  local key="$FRAMEVORY_DIR/release-key.pub" installed
  if [[ -f "$key" ]] && ! cmp -s "$key" "$BUNDLE_DIR/release-key.pub"; then
    die "this bundle has another release key than the installation; use 'framevory update'"
  fi
  installed="$(installed_version)"
  if [[ -n "$installed" && "$installed" != "$(bundle_version "$BUNDLE_DIR")" ]]; then
    die "Framevory $installed is installed; use 'framevory update' with this bundle to change the version"
  fi
}

install_files() {
  run install -d -m 0750 "$FRAMEVORY_DIR"
  run install -d -m 0750 "$FRAMEVORY_DIR/state"
  run install -d -m 0700 "$FRAMEVORY_DIR/backup"
  if [[ ! -f "$FRAMEVORY_DIR/release-key.pub" ]]; then
    run install -m 0644 "$BUNDLE_DIR/release-key.pub" "$FRAMEVORY_DIR/release-key.pub"
  fi
  if [[ "$BUNDLE_DIR" != "$FRAMEVORY_DIR/release" ]]; then
    if [[ "$DRY_RUN" -eq 1 ]]; then
      run install_release "$BUNDLE_DIR"
    else
      install_release "$BUNDLE_DIR"
      rm -rf -- "$FRAMEVORY_DIR/state/previous-release"
    fi
  fi
  run ln -sfn "$FRAMEVORY_DIR/release/framevory" "$COMMAND_LINK"
}

pull_release_images() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    say "+ docker pull of each image in release.env that is missing"
    return 0
  fi
  pull_images "$FRAMEVORY_DIR/release/release.env"
}

# --- configuration ---------------------------------------------------------

setup_done() { [[ -f "$FRAMEVORY_DIR/state/setup-done" ]]; }

engine() {
  local tty=() options=()
  [[ -t 0 && -t 1 ]] && tty=(-t)
  setup_done && options+=(--setup-done)
  docker run --rm -i "${tty[@]}" --user 0:0 --cap-drop ALL \
    --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER \
    --security-opt no-new-privileges:true \
    -v "$FRAMEVORY_DIR:/install" "$@" "$(backend_image)" \
    framevory-install "$ENGINE_MODE" --dir /install "${options[@]}" "${ENGINE_ARGUMENTS[@]}"
}

web_address() {
  if [[ "$WEB_BIND" == "0.0.0.0" ]]; then
    warn "the setup page is reachable from the network over plain HTTP"
    printf 'http://%s:%s\n' "$(hostname -I | awk '{print $1}')" "$WEB_PORT"
  else
    printf 'http://%s:%s\n' "$WEB_BIND" "$WEB_PORT"
  fi
}

configure() {
  local code=0
  ENGINE_MODE="$MODE"
  ENGINE_ARGUMENTS=()
  if [[ "$DRY_RUN" -eq 1 ]]; then
    say "+ docker run $(backend_image) framevory-install $MODE --dir /install"
    return 0
  fi
  case "$MODE" in
    terminal) engine || code=$? ;;
    web)
      say "If this server has no browser, open an SSH tunnel first, for example:"
      say "  ssh -L $WEB_PORT:127.0.0.1:$WEB_PORT root@this-server"
      ENGINE_ARGUMENTS=(--url "$(web_address)")
      engine -p "$WEB_BIND:$WEB_PORT:8099" || code=$?
      ;;
    unattended)
      ENGINE_ARGUMENTS=(--answers /run/framevory/answers.yaml)
      engine -v "$ANSWERS:/run/framevory/answers.yaml:ro" || code=$?
      ;;
  esac
  case "$code" in
    0) ;;
    "$EXIT_ENGINE_CANCELLED") die "the configuration was cancelled; nothing was changed" "$code" ;;
    *) die "the configuration was not written (exit code $code)" "$code" ;;
  esac
}

check_folders() {
  local folder
  [[ -f "$FRAMEVORY_DIR/compose.media.yaml" ]] || return 0
  while IFS= read -r folder; do
    [[ -d "$folder" ]] || die "the server folder $folder does not exist"
    docker run --rm --user "$CONTAINER_UID" --network none -v "$folder:/check:ro" \
      --entrypoint ls "$(backend_image)" /check >/dev/null 2>&1 ||
      die "Framevory (user $CONTAINER_UID) cannot read $folder; give it read access"
    say "Server folder: $folder"
  done < <(sed -n 's/^ *source: *//p' "$FRAMEVORY_DIR/compose.media.yaml" | sort -u)
}

prepare_backup_folder() {
  local target
  [[ -s "$FRAMEVORY_DIR/secrets/backup_target" ]] || return 0
  if [[ "$(cat "$FRAMEVORY_DIR/secrets/backup_target")" == "/repository" ]]; then
    target="$(backup_dir)"
    install -d -m 0700 "$target"
    say "Backup folder: $target"
  fi
}

offer_update_button() {
  if [[ -f "$FRAMEVORY_DIR/state/update-button-off" ]]; then
    say "Update button: off; 'framevory update-button on' turns it on"
  elif update_button_possible; then
    prepare_update_button
    say "Update button: on"
  fi
}

check_ports() {
  local bind port
  for bind in "$(env_value FRAMEVORY_HTTP_BIND)" "$(env_value FRAMEVORY_HTTPS_BIND)"; do
    port="${bind##*:}"
    [[ -n "$port" ]] || continue
    if ss -ltnH "sport = :$port" 2>/dev/null | grep -q . &&
      ! compose ps --status running --services 2>/dev/null | grep -qx caddy; then
      die "port $port is in use by another program"
    fi
  done
}

# --- start, admin, summary -------------------------------------------------

start_stack() {
  check_ports
  compose up -d --wait --wait-timeout 600 --remove-orphans
  wait_healthy || die "Framevory does not answer; see 'framevory logs api'"
}

create_admin() {
  local code=0 admin_file="$FRAMEVORY_DIR/state/admin.env"
  local ADMIN_EMAIL="" ADMIN_NAME="" ADMIN_ORGANIZATION="" ADMIN_SLUG="" ADMIN_PASSWORD_FILE=""
  if setup_done; then
    say "The first administrator exists already"
    return 0
  fi
  if [[ -f "$admin_file" ]]; then
    # shellcheck source=/dev/null
    source "$admin_file"
    local options=(--email "$ADMIN_EMAIL" --name "$ADMIN_NAME" --organization "$ADMIN_ORGANIZATION" --slug "$ADMIN_SLUG")
    if [[ -n "$ADMIN_PASSWORD_FILE" ]]; then
      [[ -f "$ADMIN_PASSWORD_FILE" ]] || die "the password file $ADMIN_PASSWORD_FILE does not exist"
      compose exec -T api framevory-admin setup admin "${options[@]}" --password-stdin \
        <"$ADMIN_PASSWORD_FILE" || code=$?
    elif [[ -t 0 ]]; then
      say "Choose the password of $ADMIN_EMAIL. It is not stored on disk."
      compose exec api framevory-admin setup admin "${options[@]}" || code=$?
    else
      code=1
    fi
    if [[ "$code" -eq 0 || "$code" -eq "$EXIT_SETUP_DONE" ]]; then
      touch "$FRAMEVORY_DIR/state/setup-done"
      rm -f -- "$admin_file"
      return 0
    fi
    warn "the administrator was not created; use the setup link instead"
  fi
  code=0
  SETUP_LINK="$(compose exec -T api framevory-admin setup-token)" || code=$?
  if [[ "$code" -eq "$EXIT_SETUP_DONE" ]]; then
    touch "$FRAMEVORY_DIR/state/setup-done"
    SETUP_LINK=""
  elif [[ "$code" -ne 0 ]]; then
    die "the setup link cannot be created"
  fi
}

summary() {
  say ""
  say "Framevory $(installed_version) runs at $(public_url)"
  if [[ -n "${SETUP_LINK:-}" ]]; then
    say ""
    say "Open this link within 24 hours to create the first administrator:"
    say "  $SETUP_LINK"
    say "A new link: framevory setup-link"
  fi
  if backup_configured; then
    say ""
    say "Backups are encrypted with the password in $FRAMEVORY_DIR/secrets/backup_password."
    say "Copy that file to a safe place now; without it, nobody can restore a backup."
  else
    say ""
    say "Backups are off. Run install.sh again to set a backup folder or bucket."
  fi
  say ""
  say "Next steps: 'framevory status', 'framevory backup drill', docs/operations.md"
}

main() {
  parse_arguments "$@"
  say "Framevory installer $(bundle_version "$BUNDLE_DIR") ($MODE mode, folder $FRAMEVORY_DIR)"
  [[ "$DRY_RUN" -eq 1 ]] && say "Dry run: nothing is changed"
  step "preflight"
  preflight_system
  preflight_tools
  preflight_docker
  step "dependencies"
  install_dependencies
  step "files"
  if [[ "$DRY_RUN" -eq 1 ]] && ! command -v openssl >/dev/null 2>&1; then
    say "+ verify the bundle signature after openssl is installed"
  else
    verify_bundle "$BUNDLE_DIR" "$BUNDLE_DIR/release-key.pub"
  fi
  check_installed_release
  install_files
  step "images"
  pull_release_images
  if [[ "$DRY_RUN" -eq 1 ]]; then
    say "+ $STEPS: the remaining steps run framevory-install, docker compose up and framevory-admin"
    configure
    return 0
  fi
  step "configuration"
  configure
  step "folders"
  check_folders
  prepare_backup_folder
  offer_update_button
  step "start"
  start_stack
  step "admin"
  create_admin
  step "timer"
  install_timer
  step "summary"
  summary
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  main "$@"
fi
