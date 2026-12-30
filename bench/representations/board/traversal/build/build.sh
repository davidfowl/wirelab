#!/usr/bin/env bash
# Keep #435's publishing checks, host arguments and GC probe identical.
set -euo pipefail
umask 077
out=$(realpath "${1:?output directory}")
arm=${2:?stock, indexed or array}
mode=${3:?ordinary or probe}
case "$arm" in stock|indexed|array) ;; *) exit 2 ;; esac
pin=e204023f0d454caf4c837131e8221ba40da8bed7
base=bench/representations/board/first/build
here=bench/representations/board/traversal/build
script=$(mktemp "$out/publish.XXXXXXXX")
trap 'rm -f -- "$script"' EXIT
git show "$pin:$base/build.sh" > "$script"
echo "fbdd486a4c0a64153a2d58bceef38f627e427246388eeb046f15f6f7a081147b  $script" | sha256sum -c -
git show "$pin:$base/indexed.patch" | cmp - "$base/indexed.patch"
# Only indexed uses the old patch. Apply the array patch to stock.
sed -i -e "s/^pin=.*/pin=$pin/" -e 's/lazy/array/g' \
    -e 's/\$arm != stock/$arm == indexed/' \
    -e "s|\$here/array.patch|$here/array.patch|" "$script"
bash "$script" "$out" "$arm" "$mode"
