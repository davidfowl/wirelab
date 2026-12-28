#!/usr/bin/env bash
# Use the original paced client and schedule. The inline arm now also
# starts with a smaller writer. Always publish stock before editing.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
d=$(dirname "$0")/..
m=bench.deployment.footprint.first_fill.writer
pin=$(python -B -c "from $m.edit import PIN; print(PIN)")
for arm in stock inline; do
    tree=$(mktemp -d)
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == inline ]]; then
        python -B -m "$m.edit" "$tree"
    fi
    dotnet build "$tree/src/csharp/Http11" -c Release --disable-build-servers -o "$out/$arm/jit"
    publish=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
    "${publish[@]}" -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$out/$arm/Store"
    python -B -m "$m.inputs" "$tree" "$out/$arm"
    (cd "$tree" && git apply -) < "$d/../counters.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$d/../conserve/config.patch"
    "${publish[@]}" -o "$tree/counters"
    cp "$tree/counters/Store" "$out/$arm/Probe"
done
