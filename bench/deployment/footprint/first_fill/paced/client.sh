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

# Exercise the same source with the existing checked client tests.
git show "$pin:bench/scale/active/main_test.go" > "$src/main_test.go"
cp "$here/pace_test.go.in" "$src/pace_test.go"
export WIRELAB_PERIOD=50ms
tests=("$src/main.go" "$src/main_test.go" "$src/pace_test.go")
WIRELAB_SENDERS=3 go test -run '^TestBarrier$' "${tests[@]}"
WIRELAB_SENDERS=1 go test -skip '^TestBarrier$' "${tests[@]}"
