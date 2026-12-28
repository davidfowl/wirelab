#!/usr/bin/env bash
# Reuse both controls, the combined build and the client from the 1 KiB run.
set -euo pipefail
prior=$(realpath "${1:?growth directory}")
out=$(realpath "${2:?fresh output directory}")
d=$(dirname "$0")/../..
m=bench.deployment.footprint.first_fill.writer
pin=$(python -B -c "from $m.edit import PIN; print(PIN)")
cp "$prior"/{client,nginx} "$out/"
cp -r "$prior/stock" "$out/stock"
cp -r "$prior/inline" "$out/both"
for arm in read writer; do
    tree=$(mktemp -d)
    files=(global.json Directory.Build.props src/csharp comparison/boundary/csharp)
    git archive "$pin" "${files[@]}" | tar -xC "$tree"
    if [[ $arm == read ]]; then
        python -B -m bench.deployment.footprint.first_fill.edit "$tree"
    else
        python -B -m "$m.edit" "$tree"
        # Leave only the response array and write placement changes.
        git archive "$pin" src/csharp/Server.cs | tar -xC "$tree"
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
