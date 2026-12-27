#!/usr/bin/env bash
# Prepare fresh compiler outputs from a matching native execution root.
# The graph and the supplied contracts must come from the selected revision.
set -euo pipefail
if (( $# < 2 || $# > 3 )); then
    echo 'usage: bash prepare.sh FRESH_DIRECTORY EXECUTION_ROOT [REVISION]' >&2
    exit 2
fi
base=$(realpath -e "$2")
mkdir "$1"
out=$(realpath -e "$1")
dest="$out/src/rattle"
bin=bazel-out/k8-fastbuild/bin
git archive "${3:-HEAD}" -- src/rattle '*.blood' | tar -xf - -C "$out"
mkdir -p "$dest/$bin"
ln -s "$base/external" "$dest/external"
for package in external clock reset chain upgrade lines framing outbound declaration grant; do
    ln -s "$(realpath -e "$base/$bin/$package")" "$dest/$bin/$package"
done
# Leave the library theorem and Blood checks absent. Never copy action caches.
for input in "$base/$bin"/http11.{rtb,rtc,rtg,rti,contracts,contracts.below,contracts.layouts,contracts.records}; do
    cp "$input" "$dest/$bin/"
done
