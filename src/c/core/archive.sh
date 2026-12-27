#!/bin/sh
# Build a fresh archive with the caller's compiler flags and output path.
set -eu
src=$(dirname "$0")
out=$1
shift
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for unit in reader syntax framing body target options exchange connection listener; do
    "${CC:-cc}" "$@" -c "$src/$unit.c" -o "$work/$unit.o"
done
ar rcs "$work/libwirelab.a" "$work"/*.o
mv "$work/libwirelab.a" "$out"
