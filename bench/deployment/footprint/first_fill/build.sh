#!/usr/bin/env bash
# A single executable for ordinary runs per arm. Counter probes are separate.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
scratch=$(realpath "${2:?empty temporary directory}")
here=$(dirname "$0")
pin=$(python -B -c 'from bench.deployment.footprint.first_fill.edit import PIN; print(PIN)')
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$scratch"
cp "$scratch/comparison/boundary/csharp/Program.cs" "$scratch/store.cs"
git show "$pin:bench/scale/active/main.go" > "$scratch/main.go"
(cd "$scratch" && git apply --unidiff-zero -) < "$here/../conserve/lanes.patch"
go build -o "$out/client" "$scratch/main.go"
publish=(dotnet publish "$scratch/comparison/boundary/csharp" -c Release --disable-build-servers
    -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
    -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
for arm in stock inline; do
    if [[ $arm == inline ]]; then
        python -B "$here/edit.py" "$scratch"
    fi
    dotnet build "$scratch/src/csharp/Http11" -c Release --disable-build-servers -o "$out/$arm/jit"
done
for arm in inline stock; do
    if [[ $arm == stock ]]; then
        git show "$pin:src/csharp/Server.cs" > "$scratch/src/csharp/Server.cs"
        cp "$scratch/store.cs" "$scratch/comparison/boundary/csharp/Program.cs"
    fi
    "${publish[@]}" -o "$scratch/ordinary"
    cp "$scratch/ordinary/Store" "$out/$arm/Store"
    (cd "$scratch" && git apply -) < "$here/../counters.patch"
    (cd "$scratch" && git apply --unidiff-zero -) < "$here/../conserve/config.patch"
    "${publish[@]}" -o "$scratch/counters"
    cp "$scratch/counters/Store" "$out/$arm/Probe"
done
