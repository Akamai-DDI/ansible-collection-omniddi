#!/usr/bin/env bash
# Writes the sanity ignore files: modules and plugins carry the proprietary license, not a GPLv3 header.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."
entries="$(find plugins/modules plugins/lookup plugins/inventory -name '*.py' | sort | sed 's/$/ validate-modules:missing-gplv3-license/')"
for version in 2.20 2.21 2.22; do
  printf '%s\n' "$entries" >"tests/sanity/ignore-${version}.txt"
done
