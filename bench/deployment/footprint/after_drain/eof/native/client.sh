#!/usr/bin/env bash
set -euo pipefail
here=$(dirname "$0")
first=$here/../../../first_fill
out=$(realpath "${1:?output directory}")
src=$(mktemp -d)
bash "$first/paced/client.sh" "$src" "$src"
(cd "$src" && git apply --unidiff-zero -) < "$first/writer/growth/body.patch"
(cd "$src" && git apply --unidiff-zero -) < "$here/barrier.patch"
tests=("$src/main.go" "$src/main_test.go" "$src/pace_test.go")
export WIRELAB_PERIOD=50ms
WIRELAB_SENDERS=3 go test -run '^TestBarrier$' "${tests[@]}"
WIRELAB_SENDERS=1 go test -skip '^TestBarrier$' "${tests[@]}"
go build -o "$out/client" "$src/main.go"
