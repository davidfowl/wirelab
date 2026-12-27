#!/usr/bin/env bash
# One native executable for all three C# arms. The counter host is separate.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
scratch=$(realpath "${2:?empty temporary directory}")
here=$(dirname "$0")
pin=231405aae95261b37684d9004c3d5076f9b0c3db
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$scratch"
publish=(dotnet publish "$scratch/comparison/boundary/csharp" -c Release --disable-build-servers
    -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true
    -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
"${publish[@]}" -o "$scratch/stock"
cp "$scratch/stock/Store" "$out/Store"
(cd "$scratch" && git apply -) < "$here/../counters.patch"
(cd "$scratch" && git apply --unidiff-zero -) < "$here/config.patch"
"${publish[@]}" -o "$scratch/probe"
cp "$scratch/probe/Store" "$out/Probe"
git show "$pin:bench/scale/active/main.go" > "$scratch/main.go"
(cd "$scratch" && git apply --unidiff-zero -) < "$here/lanes.patch"
go build -o "$out/client" "$scratch/main.go"
git diff --exit-code "$pin" -- comparison/boundary/origin.go
go build -o "$out/origin" comparison/boundary/origin.go
