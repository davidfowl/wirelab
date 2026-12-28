#!/usr/bin/env bash
# Build ordinary and diagnostic AOT links separately.
set -euo pipefail
umask 077
out=$(realpath "${1:?private output directory}")
here=bench/deployment/footprint/after_drain/eof
app=comparison/boundary/csharp
pin=3e03dd071a9ee5994f7409831029ce1aef45504e
kind=${2:-ordinary}
case "$kind" in ordinary|probe) ;; *) exit 2 ;; esac
for arm in stock skip; do
    dir="$out/$arm-$kind"
    mkdir "$dir" "$dir/tree"
    git archive "$pin" global.json Directory.Build.props src/csharp "$app" | tar -xC "$dir/tree"
    if [[ $arm == skip ]]; then
        (cd "$dir/tree" && git apply -) < "$here/skip.patch"
    fi
    if [[ $kind == probe ]]; then
        (cd "$dir/tree" && git apply -) < "$here/../../counters.patch"
        python -B -m bench.deployment.footprint.budget26.config "$dir/tree"
    fi
    dotnet publish "$dir/tree/$app" -c Release --disable-build-servers "-p:PathMap=$dir/tree=/src" \
        -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true -o "$dir/app"
done
