#!/usr/bin/env bash
# From the repository root, with a private, empty work directory.
set -euo pipefail
umask 077
out=$(realpath "${1:?specify a work directory}")
d=$(dirname "$0")
for rev in 77a253cb83787356426c857b00df6bbf90e9744f 90329ad4a6529c8af811299b0943bd151653144e; do
    pin="$out/${rev:0:8}"
    mkdir "$pin" "$pin/tree"
    git archive "$rev" src/csharp comparison/boundary/csharp global.json Directory.Build.props |
        tar -xC "$pin/tree"
    dotnet publish "$pin/tree/comparison/boundary/csharp" -c Release --disable-build-servers -o "$pin/app"
done
python -B -m bench.deployment.smallest.client "$out/load"
mkdir "$out/reader"
cp "$d"/../Reader/{Program.cs,Buffers.cs,Reader.csproj} "$out/reader"
(cd "$out/reader" && patch --batch --fuzz=0 -p1) < "$d/reader.patch"
dotnet build "$out/reader/Reader.csproj" -c Release --disable-build-servers -o "$out/read"
dotnet build "$d/Hook/NativeHook.csproj" -c Release --disable-build-servers \
    --artifacts-path "$out/hookbuild" -o "$out/hook"
