#!/bin/sh
# Each target must build with only its own sources and dependencies present.
set -eu
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for target in core app fixtures; do
    dir="$work/$target"
    mkdir "$dir"
    cp -R core build.sh "$dir/"
    if [ "$target" != core ]; then
        cp -R handlers "$target" "$dir/"
    fi
    "$dir/build.sh" "$target"
    test -s "$dir/bin/libwirelab.a"
done
test ! -e "$work/core/bin/example"
test ! -e "$work/core/bin/listener"
test -x "$work/app/bin/example"
test ! -e "$work/app/bin/listener"
test ! -e "$work/fixtures/bin/example"
echo "C17 core, app and fixtures built independently"

# Inspect the linked consumers. An archive cannot impose linker policy.
for name in example listener shutdown upload handoff; do
    exe="$work/fixtures/bin/$name"
    if [ "$name" = example ]; then exe="$work/app/bin/example"; fi
    test -x "$exe"
    echo "Checking release ELF settings for ${exe##*/}"
    LC_ALL=C readelf -W -l -d "$exe" > "$work/elf"
    grep -Eq 'GNU_STACK .* RW ' "$work/elf"
    grep -q GNU_RELRO "$work/elf"
    grep -Eq 'BIND_NOW|FLAGS_1.*NOW' "$work/elf"
    grep -q 'FLAGS_1.*PIE' "$work/elf"
done
