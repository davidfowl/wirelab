#!/usr/bin/env bash
# Add only application marks and EventPipe support in disposable exports.
set -euo pipefail
umask 077
out=$(realpath "${1:?output with the 1 KiB client and trace reader}")
pin=1e3bb3f810a590e56a7f402f197520c4536a6214
d=bench/deployment/footprint
m=bench.deployment.footprint
for name in stock library; do
    tree="$out/$name-tree"
    mkdir -p "$out/$name"
    mkdir "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    (cd "$tree" && git apply -) < "$d/counters.patch"
    if [[ $name == library ]]; then
        python -B -m "$m.first_fill.writer.edit" "$tree"
    fi
    python -B -m "$m.budget26.factors.progress.host" "$tree"
    dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers \
        -r linux-x64 --self-contained -p:PublishAot=true -p:EventSourceSupport=true \
        -p:InvariantGlobalization=true -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true \
        "-p:PathMap=$tree=/src" -o "$out/$name"
done
