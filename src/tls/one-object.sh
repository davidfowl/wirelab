#!/usr/bin/env bash
# Put the static library into one object that shows our functions and nothing else.
#
#     bash src/tls/one-object.sh ../rattle/tls/libhttp11_tls_only.a
#
# The library has Rust's standard library inside. A program with Rust code of its own has that
# too, and could not link both. The path counts from src/tls.
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -r "$work"' EXIT
grep -o 'extern "C" fn http11_tls_[a-z_]*' src/lib.rs | cut -d' ' -f4 > "$work/names"
mapfile -t names < "$work/names"
# What none of our functions reaches goes. So do section groups, which the next linker would
# take from the program's own copy.
ld -r --force-group-allocation --gc-sections --entry="${names[0]}" "${names[@]/#/--undefined=}" \
  -o "$work/http11_tls.o" target/release/libhttp11_tls.a
objcopy --keep-global-symbols="$work/names" "$work/http11_tls.o"
rm -f "$1"
ar crs "$1" "$work/http11_tls.o"
