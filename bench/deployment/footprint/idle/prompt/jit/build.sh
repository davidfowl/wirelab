#!/usr/bin/env bash
# Repeat the Linux read control without Native AOT. Build only the store and client.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
pin=2f56e30bf7b2ad4cc33511fbcb2a7696146351e3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp bench/scale/active/main.go | tar -xC "$work"
go build -o "$out/active" "$work/bench/scale/active/main.go"
for arm in shipping direct; do
    tree="$work/$arm"
    mkdir "$tree" "$out/$arm"
    ln "$out/active" "$out/$arm/active"
    cp -r "$work"/{global.json,Directory.Build.props,src,comparison} "$tree"
    if [[ "$arm" == direct ]]; then
        guard='transport is NetworkStream or WatchedStream)'
        test "$(grep -Fc "$guard" "$tree/src/csharp/Wire.cs")" = 1
        sed -i "s/$guard/transport is NetworkStream)/" "$tree/src/csharp/Wire.cs"
    fi
    dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers \
        -p:PathMap="$tree=/src" -o "$out/$arm/jit"
done
