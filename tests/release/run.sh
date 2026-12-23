#!/usr/bin/env bash
# Tests the release scripts against a throwaway git repository and a stubbed gh CLI.
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
scripts="${repo_root}/.github/scripts"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

passed=0
failed=0

make_stub_gh() {
  mkdir -p "${work}/bin"
  cat >"${work}/bin/gh" <<'STUB'
#!/usr/bin/env bash
echo "gh $*" >>"${GH_LOG}"
case "$1 $2" in
  "api repos/"*)
    if [[ "$2" == */compare/* ]]; then
      echo "${GH_COMPARE_STATUS:-identical}"
      exit 0
    fi
    case "${GH_RELEASE_LOOKUP:-missing}" in
      exists) exit 0 ;;
      missing) echo "gh: Not Found (HTTP 404)" >&2; exit 1 ;;
      *) echo "gh: Server Error (HTTP 500)" >&2; exit 1 ;;
    esac
    ;;
  "release view")
    [[ -n "${GH_RELEASE_JSON:-}" ]] || { echo "release not found" >&2; exit 1; }
    echo "${GH_RELEASE_JSON}"
    ;;
  "release edit") exit 0 ;;
  "release download")
    dir=""
    while [[ $# -gt 0 ]]; do
      [[ "$1" == "--dir" ]] && dir="$2"
      shift
    done
    cp "${GH_ASSET_DIR:?}"/* "$dir"/
    ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
STUB
  chmod +x "${work}/bin/gh"
}

new_repo() {
  local version="$1" heading="$2" galaxy_version="${3:-$1}"
  rm -rf "${work}/origin.git" "${work}/clone"
  git init -q --bare -b master "${work}/origin.git"
  git clone -q "${work}/origin.git" "${work}/clone" 2>/dev/null
  cp "${repo_root}/GNUmakefile" "${work}/clone/"
  printf '%s\n' "$version" >"${work}/clone/VERSION"
  printf 'namespace: akamai_ddi\nname: omniddi\nversion: %s\n' "$galaxy_version" >"${work}/clone/galaxy.yml"
  printf '# Changelog\n\n## %s %s\n\n- Change.\n' "$version" "$heading" >"${work}/clone/CHANGELOG.md"
  mkdir -p "${work}/clone/plugins/module_utils"
  printf 'COLLECTION_VERSION = "%s"\n' "$version" >"${work}/clone/plugins/module_utils/transport.py"
  git -C "${work}/clone" add -A
  git -C "${work}/clone" -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false commit -q -m init
  git -C "${work}/clone" push -q origin master 2>/dev/null
}

run_plan() {
  local event="$1" ref_type="$2" ref_name="$3"
  : >"${work}/out"
  : >"${work}/gh.log"
  (
    cd "${work}/clone"
    PATH="${work}/bin:${PATH}" GH_LOG="${work}/gh.log" GITHUB_OUTPUT="${work}/out" \
      GITHUB_REPOSITORY=Akamai-DDI/example SIGNING_KEY_FILE="${work}/signing-key.asc" EVENT="$event" REF_TYPE="$ref_type" REF_NAME="$ref_name" \
      SHA="$(git rev-parse HEAD)" "${scripts}/release-plan.sh"
  ) >"${work}/stdout" 2>"${work}/stderr"
}

run_promote() {
  local tag="$1"
  : >"${work}/gh.log"
  PATH="${work}/bin:${PATH}" GH_LOG="${work}/gh.log" GITHUB_REPOSITORY=Akamai-DDI/example \
    GH_ASSET_DIR="${GH_ASSET_DIR:-${work}/assets}" SIGNING_KEY_FILE="${work}/signing-key.asc" \
    TAG="$tag" COLLECTION=akamai_ddi-omniddi "${scripts}/promote-release.sh" >"${work}/stdout" 2>"${work}/stderr"
}

check() {
  local name="$1" case_fn="$2"
  if "$case_fn"; then
    passed=$((passed + 1))
    echo "ok   ${name}"
  else
    failed=$((failed + 1))
    echo "FAIL ${name}"
    sed 's/^/     /' "${work}/stderr" "${work}/stdout" 2>/dev/null || true
  fi
}

output_has() { grep -qxF "$1" "${work}/out"; }
stderr_has() { grep -qF "$1" "${work}/stderr"; }
gh_called() { grep -qF "$1" "${work}/gh.log"; }

assets_json() {
  local names="" name
  for name in "$@"; do names+="{\"name\":\"${name}\"},"; done
  printf '{"isDraft":false,"isPrerelease":true,"assets":[%s]}' "${names%,}"
}

plan_unreleased_branch_skips() { run_plan push branch master && output_has release=false; }
plan_unreleased_tag_refused() { ! run_plan push tag v0.1.0 && stderr_has "still marks 0.1.0 as Unreleased"; }
plan_dated_releases() {
  GH_RELEASE_LOOKUP=missing run_plan push branch master &&
    output_has release=true && output_has tag=v0.1.0 && output_has create_tag=true
}
plan_already_released_skips() { GH_RELEASE_LOOKUP=exists run_plan push branch master && output_has release=false; }
plan_api_error_refused() {
  ! GH_RELEASE_LOOKUP=error run_plan push branch master && stderr_has "Could not check for an existing v0.1.0 release"
}
plan_tag_mismatch_refused() { ! run_plan push tag v9.9.9 && stderr_has "does not match VERSION 0.1.0"; }
plan_unsigned_tag_refused() {
  ! GH_RELEASE_LOOKUP=missing run_plan push tag v0.1.0 && stderr_has "is not signed by the release signing key"
}
plan_signed_tag_reused() {
  GH_RELEASE_LOOKUP=missing run_plan push tag v0.1.0 && output_has create_tag=false && output_has release=true
}
plan_undated_heading_refused() {
  ! run_plan push branch master && stderr_has "must end in (Unreleased) or (YYYY-MM-DD)"
}
plan_off_branch_refused() {
  git -C "${work}/clone" checkout -q -b side
  git -C "${work}/clone" -c user.name=test -c user.email=test@example.invalid -c commit.gpgsign=false \
    commit -q --allow-empty -m side
  ! GH_RELEASE_LOOKUP=missing run_plan workflow_dispatch branch side && stderr_has "is not on master"
}
plan_galaxy_mismatch_refused() {
  ! run_plan push branch master && stderr_has "galaxy.yml version does not match VERSION 0.1.0"
}

promote_suffix_refused() { ! run_promote v1.0.0-rc.1 && stderr_has "not a stable version tag"; }
promote_happy_path() {
  GH_RELEASE_JSON="$(all_assets)" run_promote v1.0.0 &&
    gh_called "release edit v1.0.0 --repo Akamai-DDI/example --prerelease=false --latest"
}
promote_tampered_archive_refused() {
  make_assets "${work}/tampered"
  echo extra >>"${work}/tampered/akamai_ddi-omniddi-1.0.0.tar.gz"
  ! GH_ASSET_DIR="${work}/tampered" GH_RELEASE_JSON="$(all_assets)" run_promote v1.0.0 &&
    stderr_has "does not match" && ! gh_called "release edit"
}
promote_bad_signature_refused() {
  make_assets "${work}/resigned"
  echo "0000  other.tar.gz" >>"${work}/resigned/akamai_ddi-omniddi_1.0.0_SHA256SUMS"
  ! GH_ASSET_DIR="${work}/resigned" GH_RELEASE_JSON="$(all_assets)" run_promote v1.0.0 &&
    stderr_has "not signed by the release signing key" && ! gh_called "release edit"
}
promote_sums_without_archive_refused() {
  make_assets "${work}/noentry" "other.tar.gz"
  ! GH_ASSET_DIR="${work}/noentry" GH_RELEASE_JSON="$(all_assets)" run_promote v1.0.0 &&
    stderr_has "has no entry for akamai_ddi-omniddi-1.0.0.tar.gz"
}
promote_missing_sig_refused() {
  ! GH_RELEASE_JSON="$(assets_json akamai_ddi-omniddi-1.0.0.tar.gz akamai_ddi-omniddi_1.0.0_SHA256SUMS)" run_promote v1.0.0 &&
    stderr_has "missing its akamai_ddi-omniddi_1.0.0_SHA256SUMS.sig asset"
}
promote_ahead_refused() {
  ! GH_COMPARE_STATUS=ahead GH_RELEASE_JSON="$(all_assets)" run_promote v1.0.0 && stderr_has "is not on master"
}
promote_full_release_untouched() {
  GH_RELEASE_JSON='{"isDraft":false,"isPrerelease":false,"assets":[]}' run_promote v1.0.0 && ! gh_called "release edit"
}

all_assets() {
  assets_json akamai_ddi-omniddi-1.0.0.tar.gz akamai_ddi-omniddi_1.0.0_SHA256SUMS akamai_ddi-omniddi_1.0.0_SHA256SUMS.sig
}

make_test_signing_key() {
  export GNUPGHOME="${work}/gnupg"
  mkdir -p "$GNUPGHOME"
  chmod 700 "$GNUPGHOME"
  gpg --batch --quiet --passphrase '' --quick-gen-key "Release Test <release-test@example.invalid>" ed25519 sign never 2>/dev/null
  gpg --batch --quiet --armor --export release-test@example.invalid >"${work}/signing-key.asc"
}

make_assets() {
  local dir="$1" listed="${2:-akamai_ddi-omniddi-1.0.0.tar.gz}"
  mkdir -p "$dir"
  echo "collection" >"${dir}/akamai_ddi-omniddi-1.0.0.tar.gz"
  [[ "$listed" == "akamai_ddi-omniddi-1.0.0.tar.gz" ]] || echo "other" >"${dir}/${listed}"
  (cd "$dir" && shasum -a 256 "$listed" >akamai_ddi-omniddi_1.0.0_SHA256SUMS)
  gpg --batch --quiet --yes --local-user release-test@example.invalid --output "${dir}/akamai_ddi-omniddi_1.0.0_SHA256SUMS.sig" \
    --detach-sign "${dir}/akamai_ddi-omniddi_1.0.0_SHA256SUMS"
}

make_stub_gh
make_test_signing_key
make_assets "${work}/assets"

new_repo 0.1.0 "(Unreleased)"
check "plan: unreleased version on a branch push is skipped" plan_unreleased_branch_skips
check "plan: unreleased version on a tag push is refused" plan_unreleased_tag_refused

new_repo 0.1.0 "(2026-12-07)"
check "plan: dated version with no release is released from master" plan_dated_releases
check "plan: version already released is skipped" plan_already_released_skips
check "plan: GitHub API error is refused, not skipped" plan_api_error_refused
check "plan: tag that does not match VERSION is refused" plan_tag_mismatch_refused
check "plan: commit that is not on master is refused" plan_off_branch_refused
git -C "${work}/clone" checkout -q master
git -C "${work}/clone" tag v0.1.0
check "plan: existing unsigned tag is refused" plan_unsigned_tag_refused
git -C "${work}/clone" tag -d v0.1.0 >/dev/null
git -C "${work}/clone" -c user.name=test -c user.email=test@example.invalid -c user.signingkey=release-test@example.invalid -c gpg.program=gpg tag -s v0.1.0 -m v0.1.0
check "plan: existing signed tag is released without creating a new one" plan_signed_tag_reused

new_repo 0.1.0 "(TBD)"
check "plan: changelog heading that is neither Unreleased nor dated is refused" plan_undated_heading_refused

new_repo 0.1.0 "(2026-12-07)" 0.0.9
check "plan: galaxy.yml version that differs from VERSION is refused" plan_galaxy_mismatch_refused

check "promote: tag with a suffix stays a pre-release" promote_suffix_refused
check "promote: release with every asset on master becomes latest" promote_happy_path
check "promote: release missing its signature is refused" promote_missing_sig_refused
check "promote: archive that does not match its checksum is refused" promote_tampered_archive_refused
check "promote: checksums changed after signing are refused" promote_bad_signature_refused
check "promote: checksums without an entry for the archive are refused" promote_sums_without_archive_refused
check "promote: release whose tag is ahead of master is refused" promote_ahead_refused
check "promote: full release is left alone" promote_full_release_untouched

echo "${passed} passed, ${failed} failed"
[[ "$failed" -eq 0 ]]
