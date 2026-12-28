#!/usr/bin/env bash
# Two clean exports, no changes to the repository checkout.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
root=bench/deployment/footprint
module=bench.deployment.footprint.first_fill.writer
pin=1ff991c5cd7a6f42461c100cfa150c8474438aa4
mkdir "$out"
for arm in stock scratch; do
    tree=$(mktemp -d)
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == scratch ]]; then
        (cd "$tree" && git apply --unidiff-zero -) < "$root/response_size/compact.patch"
    fi
    dotnet build "$tree/src/csharp/Http11" -c Release --disable-build-servers "-p:PathMap=$tree=/wirelab" -o "$out/$arm/jit"
    publish=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true "-p:PathMap=$tree=/wirelab")
    "${publish[@]}" -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$out/$arm/Store"
    python -B -m "$module.inputs" "$tree" "$out/$arm"
    (cd "$tree" && git apply -) < "$root/counters.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$root/conserve/config.patch"
    "${publish[@]}" -o "$tree/counters"
    cp "$tree/counters/Store" "$out/$arm/Probe"
    cmp "$tree/src/csharp/Http11/bin/Release/net11.0/Http11.dll" "$out/$arm/jit/Http11.dll"
done
bash "$root/first_fill/writer/growth/client.sh" "$out"
