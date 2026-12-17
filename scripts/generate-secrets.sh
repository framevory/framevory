#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: $0 SECRETS_DIR" >&2
  exit 2
}

random_hex() {
  od -An -vtx1 -N"$1" /dev/urandom | tr -d ' \n'
}

write_if_missing() {
  local path="$1" value="$2"
  if [[ ! -s "$path" ]]; then
    printf '%s' "$value" > "$path"
  fi
}

main() {
  [[ $# -eq 1 ]] || usage
  local dir="$1"
  umask 077
  mkdir -p "$dir"
  chmod 700 "$dir"
  for name in db_owner_password db_app_password redis_password storage_secret_key instance_secret_key; do
    write_if_missing "$dir/$name" "$(random_hex 32)"
  done
  write_if_missing "$dir/storage_access_key" "framevory$(random_hex 8)"
  for name in ai_default backup_target backup_password backup_s3_access_key backup_s3_secret_key; do
    touch "$dir/$name"  # optional; an empty file means not set
  done
  chmod 644 "$dir"/*  # readable by non-root containers; the 0700 directory blocks other host users
  echo "Secrets ready in $dir"
}

main "$@"
