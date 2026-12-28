#!/usr/bin/env bash
# Build disposable .NET 11 stores. No source in the working tree changes.
set -euo pipefail
umask 077
d=bench/deployment/footprint
here=$d/after_drain/eof
root=$(realpath "${1:?private output directory}")
pin=3e03dd071a9ee5994f7409831029ce1aef45504e
for arm in stock skip mutant; do
    tree="$root/$arm-tree"
    mkdir "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    (cd "$tree" && git apply -) < "$d/counters.patch"
    if [[ $arm != stock ]]; then
        (cd "$tree" && git apply -) < "$here/skip.patch"
    fi
    python -B "$here/instrument.py" "$tree" "$arm"
    dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers \
        "-p:PathMap=$tree=/src" -o "$root/$arm"
done
