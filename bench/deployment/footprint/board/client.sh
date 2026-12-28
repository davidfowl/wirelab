#!/usr/bin/env bash
# Replay the paced GET and final reuse barrier against the board sample.
set -euo pipefail
here=$(dirname "$0")
first=$here/../first_fill
out=$(realpath "${1:?output directory}")
src=$(mktemp -d)
trap 'rm -rf "$src"' EXIT
bash "$first/paced/client.sh" "$src" "$src"
for patch in "$first/writer/growth/body.patch" "$here/../after_drain/eof/native/barrier.patch" "$here/client.patch"; do
    (cd "$src" && git apply --unidiff-zero -) < "$patch"
done
tests=("$src/main.go" "$src/main_test.go" "$src/pace_test.go")
export WIRELAB_PERIOD=50ms
WIRELAB_SENDERS=3 go test -run '^TestBarrier$' "${tests[@]}"
WIRELAB_SENDERS=1 go test -skip '^TestBarrier$' "${tests[@]}"
go build -o "$out/client" "$src/main.go"
