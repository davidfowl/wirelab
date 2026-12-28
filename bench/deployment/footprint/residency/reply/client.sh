#!/usr/bin/env bash
# Measure status-line reads on the same paced, checked 1 KiB workload.
set -euo pipefail
here=$(dirname "$0")
out=$(realpath -m "${1:?output directory}")
mkdir -p "$out"
src=$(mktemp -d)
first="$here/../../first_fill"
bash "$first/paced/client.sh" "$src" "$src"
(cd "$src" && git apply --unidiff-zero -) < "$first/writer/growth/body.patch"
(cd "$src" && git apply --unidiff-zero -) < "$here/status.patch"
cp "$here/status_test.go.in" "$src/status_test.go"
export WIRELAB_PERIOD=50ms
WIRELAB_SENDERS=3 go test -run '^TestBarrier$' "$src"/*.go
WIRELAB_SENDERS=1 go test -skip '^TestBarrier$' "$src"/*.go
go build -o "$out/client" "$src/main.go"
