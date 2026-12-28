#!/usr/bin/env bash
# Use the 1 KiB paced harness unchanged. Its "shipping" arm is our
# experimental patch, "direct" and "copy" are the identical base server.
set -euo pipefail
out=$(realpath "${1:?fresh output directory with nginx and client}")
pin=3e615d4928e672c2aed5ab064e3624296250b955
root=bench/deployment/footprint
mkdir "$out"/{direct,shipping,copy}
for arm in direct shipping; do
    tree=$(mktemp -d)
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == shipping ]]; then
        (cd "$tree" && git apply -) < bench/csharp/lazy_send/lazy.patch
    fi
    target=$out/$arm
    dotnet build "$tree/src/csharp/Http11" -c Release --disable-build-servers -o "$target/jit"
    publish=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
    "${publish[@]}" -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$target/"
    python -B -m bench.deployment.footprint.first_fill.writer.inputs "$tree" "$target"
    (cd "$tree" && git apply -) < "$root/counters.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$root/conserve/config.patch"
    "${publish[@]}" -o "$tree/counters"
    cp "$tree/counters/Store" "$target/Probe"
    cmp "$target/jit/Http11.dll" "$tree/src/csharp/Http11/bin/Release/net11.0/Http11.dll"
done
ln "$out/direct/Store" "$out/copy/Store"
