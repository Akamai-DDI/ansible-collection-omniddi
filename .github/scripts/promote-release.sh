#!/usr/bin/env bash
# Promotes a verified pre-release to the full, latest release.
set -euo pipefail
# shellcheck source=signing.sh
source "$(dirname "${BASH_SOURCE[0]}")/signing.sh"

tag="${TAG:?TAG is required}"
repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
release_branch="${RELEASE_BRANCH:-master}"
collection="${COLLECTION:?COLLECTION is required}"

fail() {
  echo "::error title=Promotion refused::$1" >&2
  exit 1
}

[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] ||
  fail "${tag} is not a stable version tag like v1.2.3; versions with a suffix stay pre-releases"
version="${tag#v}"

release_json="$(gh release view "$tag" --repo "$repo" --json isDraft,isPrerelease,assets 2>&1)" ||
  fail "No release found for ${tag}: ${release_json}"

[[ "$(jq -r '.isDraft' <<<"$release_json")" == "false" ]] || fail "${tag} is still a draft"
if [[ "$(jq -r '.isPrerelease' <<<"$release_json")" == "false" ]]; then
  echo "::notice title=Nothing to do::${tag} is already a full release"
  exit 0
fi

assets="$(jq -r '.assets[].name' <<<"$release_json")"
for asset in "${collection}-${version}.tar.gz" "${collection}_${version}_SHA256SUMS" "${collection}_${version}_SHA256SUMS.sig"; do
  grep -qxF -- "$asset" <<<"$assets" || fail "${tag} is missing its ${asset} asset"
done

status="$(gh api "repos/${repo}/compare/${release_branch}...${tag}" --jq '.status')" ||
  fail "Could not compare ${tag} with ${release_branch}"
[[ "$status" == "identical" || "$status" == "behind" ]] ||
  fail "${tag} is not on ${release_branch} (compare status: ${status})"

archive="${collection}-${version}.tar.gz"
sums="${collection}_${version}_SHA256SUMS"
work_dir="$(mktemp -d)"
trap 'rm -rf "$work_dir"' EXIT
gh release download "$tag" --repo "$repo" --dir "$work_dir" \
  --pattern "$archive" --pattern "$sums" --pattern "${sums}.sig" --clobber ||
  fail "Could not download the ${tag} assets"
verify_release_assets "$work_dir" "$archive" "$sums" 2>"${work_dir}/why" || fail "$(cat "${work_dir}/why")"

gh release edit "$tag" --repo "$repo" --prerelease=false --latest
echo "::notice title=Released ${tag}::${tag} is now the latest full release"
