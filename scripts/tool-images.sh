# shellcheck shell=bash
# Python, Node and uv versions of the Dockerfiles, so that one update changes every script.

dockerfile_from() {
  sed -n "s|^FROM \([^ ]*\) AS $2\$|\1|p" "$(dirname "${BASH_SOURCE[0]}")/../deploy/docker/$1.Dockerfile"
}

python_image="$(dockerfile_from backend base)"
node_image="$(dockerfile_from web build)"
uv_image="$(dockerfile_from backend uv)"
uv_version="${uv_image##*:}"
readonly python_image node_image uv_version
unset uv_image

if [[ -z "$python_image" || -z "$node_image" || -z "$uv_version" ]]; then
  echo "error: no Python, Node or uv image in deploy/docker" >&2
  exit 1
fi
