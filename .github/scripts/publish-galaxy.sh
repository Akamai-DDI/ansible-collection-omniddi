#!/usr/bin/env bash
# Publishes a full release's collection archive to Ansible Galaxy after checking its signature and checksum.
set -euo pipefail
# shellcheck source=signing.sh
source "$(dirname "${BASH_SOURCE[0]}")/signing.sh"

tag="${TAG:?TAG is required}"
repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
collection="${COLLECTION:?COLLECTION is required}"
galaxy_server="${GALAXY_SERVER:-https://galaxy.ansible.com/api/}"
work_dir="${WORK_DIR:-$(mktemp -d)}"

fail() {
  echo "::error title=Galaxy publish refused::$1" >&2
  exit 1
}

[[ -n "${GALAXY_API_KEY:-}" ]] || fail "GALAXY_API_KEY is not set"
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "${tag} is not a stable version tag like v1.2.3"
[[ "$galaxy_server" == https://* ]] || fail "GALAXY_SERVER must be an https:// URL"
version="${tag#v}"
archive="${collection}-${version}.tar.gz"
sums="${collection}_${version}_SHA256SUMS"

[[ "$(gh release view "$tag" --repo "$repo" --json isPrerelease --jq '.isPrerelease')" == "false" ]] ||
  fail "${tag} is still a pre-release; promote it first"

gh release download "$tag" --repo "$repo" --dir "$work_dir" \
  --pattern "$archive" --pattern "$sums" --pattern "${sums}.sig" --clobber
verify_release_assets "$work_dir" "$archive" "$sums" 2>"${work_dir}/why" || fail "$(cat "${work_dir}/why")"

export ANSIBLE_GALAXY_SERVER_LIST=release_target
export ANSIBLE_GALAXY_SERVER_RELEASE_TARGET_URL="$galaxy_server"
export ANSIBLE_GALAXY_SERVER_RELEASE_TARGET_TOKEN="$GALAXY_API_KEY"
ansible-galaxy collection publish "${work_dir}/${archive}" --server release_target
echo "::notice title=Published to Galaxy::${archive} is on ${galaxy_server}"
