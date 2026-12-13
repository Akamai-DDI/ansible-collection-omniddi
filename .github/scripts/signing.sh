#!/usr/bin/env bash
# Signature checks against the pinned release signing key, sourced by the release scripts.

signing_key_file="${SIGNING_KEY_FILE:-$(dirname "${BASH_SOURCE[0]}")/../keys/release-signing-key.asc}"

with_release_keyring() {
  [[ -s "$signing_key_file" ]] || { echo "Release signing key ${signing_key_file} is missing" >&2; return 1; }
  local home rc=0
  home="$(mktemp -d)"
  chmod 700 "$home"
  GNUPGHOME="$home" gpg --batch --quiet --import "$signing_key_file" 2>/dev/null || rc=$?
  if [[ "$rc" -eq 0 ]]; then
    GNUPGHOME="$home" "$@" || rc=$?
  fi
  rm -rf "$home"
  return "$rc"
}

verify_tag_signature() {
  local tag="$1"
  [[ "$(git cat-file -t "refs/tags/${tag}")" == "tag" ]] || { echo "${tag} is a lightweight tag, not a signed one" >&2; return 1; }
  with_release_keyring git verify-tag "$tag" 2>/dev/null
}

verify_file_signature() {
  local signature="$1" file="$2"
  with_release_keyring gpg --batch --quiet --verify "$signature" "$file" 2>/dev/null
}

verify_release_assets() {
  local dir="$1" archive="$2" sums="$3"
  verify_file_signature "${dir}/${sums}.sig" "${dir}/${sums}" ||
    { echo "${sums} is not signed by the release signing key" >&2; return 1; }
  awk -v name="$archive" '$2 == name || $2 == "*" name { found = 1 } END { exit !found }' "${dir}/${sums}" ||
    { echo "${sums} has no entry for ${archive}" >&2; return 1; }
  (cd "$dir" && grep -F -- "$archive" "$sums" | shasum -a 256 --check --strict >/dev/null) ||
    { echo "${archive} does not match ${sums}" >&2; return 1; }
}
