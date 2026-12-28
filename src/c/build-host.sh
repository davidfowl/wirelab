#!/bin/sh
# Build one external consumer against a fresh copy of the release archive.
set -eu
test "$#" = 2 || { echo "usage: $0 source.c output" >&2; exit 2; }
core="$(dirname "$0")/core"
. "$core/release.sh"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$core/archive.sh" "$work/libwirelab.a" $common_cflags $release_cflags
"${CC:-cc}" $common_cflags $release_cflags -I"$core" "$1" "$work/libwirelab.a" $release_ldflags -o "$2"
