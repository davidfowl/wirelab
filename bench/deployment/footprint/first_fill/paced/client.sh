#!/usr/bin/env bash
# Build the paced driver in a separate output tree, leaving the original intact.
set -euo pipefail
here=$(dirname "$0")
out=$(realpath "${1:?output directory}")
src=$(realpath "${2:?empty scratch directory}")
pin=$(python -B -c 'from bench.deployment.footprint.first_fill.edit import PIN; print(PIN)')
git show "$pin:bench/scale/active/main.go" > "$src/main.go"
(cd "$src" && git apply --unidiff-zero -) < "$here/../../conserve/lanes.patch"
(cd "$src" && git apply --unidiff-zero -) < "$here/pace.patch"
go build -o "$out/client" "$src/main.go"
