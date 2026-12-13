#!/usr/bin/env bash
# Decides whether the current commit should be released, from VERSION, galaxy.yml and CHANGELOG.md.
set -euo pipefail
# shellcheck source=signing.sh
source "$(dirname "${BASH_SOURCE[0]}")/signing.sh"

release_branch="${RELEASE_BRANCH:-master}"
event="${EVENT:?EVENT is required}"
ref_type="${REF_TYPE:?REF_TYPE is required}"
ref_name="${REF_NAME:?REF_NAME is required}"
sha="${SHA:?SHA is required}"
repo="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is required}"
out="${GITHUB_OUTPUT:-/dev/stdout}"

emit() { printf '%s=%s\n' "$1" "$2" >>"$out"; }
skip() {
  echo "::notice title=Release skipped::$1"
  emit release false
  exit 0
}
fail() {
  echo "::error title=Release refused::$1" >&2
  exit 1
}

make --no-print-directory version-check || fail "VERSION, galaxy.yml or CHANGELOG.md is invalid"
version="$(tr -d '[:space:]' <VERSION)"
tag="v${version}"

if [[ "$ref_type" == "tag" && "$ref_name" != "$tag" ]]; then
  fail "Tag ${ref_name} does not match VERSION ${version}; expected ${tag}"
fi

if grep -q "^## ${version} (Unreleased)" CHANGELOG.md; then
  if [[ "$event" == "push" && "$ref_type" == "branch" ]]; then
    skip "CHANGELOG.md marks ${version} as Unreleased; run 'make changelog-date' to date it and publish ${tag}"
  fi
  fail "CHANGELOG.md still marks ${version} as Unreleased"
fi
grep -Eq "^## ${version//./\\.} \([0-9]{4}-[0-9]{2}-[0-9]{2}\)$" CHANGELOG.md ||
  fail "CHANGELOG.md heading for ${version} must be dated as (YYYY-MM-DD); run 'make changelog-date'"

if api_err="$(gh api "repos/${repo}/releases/tags/${tag}" --silent 2>&1)"; then
  skip "${tag} is already released"
elif [[ "$api_err" != *"Not Found"* ]]; then
  fail "Could not check for an existing ${tag} release: ${api_err}"
fi

release_sha="$sha"
create_tag=true
if tag_sha="$(git rev-parse -q --verify "refs/tags/${tag}^{commit}")"; then
  verify_tag_signature "$tag" || fail "${tag} exists but is not signed by the release signing key"
  release_sha="$tag_sha"
  create_tag=false
  echo "::notice::${tag} already exists at ${tag_sha}; releasing that commit"
fi

git fetch --quiet --no-tags origin "+refs/heads/${release_branch}:refs/remotes/origin/${release_branch}"
git merge-base --is-ancestor "$release_sha" "origin/${release_branch}" ||
  fail "Commit ${release_sha} is not on ${release_branch}"

echo "::notice title=Releasing ${tag}::commit ${release_sha}, create tag: ${create_tag}"
emit release true
emit version "$version"
emit tag "$tag"
emit sha "$release_sha"
emit create_tag "$create_tag"
