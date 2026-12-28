#!/usr/bin/env bash
# Clean exports of the same commit, with the idle EOF edit in one.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
d=$(dirname "$0")/../../..
m=bench.deployment.footprint.first_fill.writer
pin=$(python -B -c "from $m.reconnect.idle.edit import PIN; print(PIN)")
for arm in stock idle; do
    tree=$(mktemp -d)
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == idle ]]; then
        python -B -m "$m.reconnect.idle.edit" "$tree"
    fi
    dotnet build "$tree/src/csharp/Http11" -c Release --disable-build-servers -o "$out/$arm/jit"
    publish=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
    "${publish[@]}" -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$out/$arm/Store"
    python -B -m "$m.reconnect.idle.inputs" "$tree" "$out/$arm"
    (cd "$tree" && git apply -) < "$d/../counters.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$d/../conserve/config.patch"
    "${publish[@]}" -o "$tree/counters"
    cp "$tree/counters/Store" "$out/$arm/Probe"
done
