#!/usr/bin/env bash
# Keep the schedule, barriers and final reuse sweep of the three-byte client.
set -euo pipefail
here=$(dirname "$0")
out=$(realpath "${1:?output directory}")
src=$(mktemp -d)
bash "$here/../../paced/client.sh" "$src" "$src"
(cd "$src" && git apply --unidiff-zero -) < "$here/body.patch"
tests=("$src/main.go" "$src/main_test.go" "$src/pace_test.go")
export WIRELAB_PERIOD=50ms
WIRELAB_SENDERS=3 go test -run '^TestBarrier$' "${tests[@]}"
WIRELAB_SENDERS=1 go test -skip '^TestBarrier$' "${tests[@]}"
go build -o "$out/client" "$src/main.go"
