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
for adapter in listener shutdown upload handoff; do
    test -x "$work/fixtures/bin/$adapter"
done
echo "C17 core, app and fixtures built independently"
