#!/usr/bin/env bash
# Export each server separately. Keep only the AOT hosts and their managed library inputs.
set -euo pipefail
out=$(realpath "${1:?new output directory}")
root=bench/deployment/footprint
pin=d406fc8e8695ca3d8b71b93bf72cc7c816d832a0
mkdir "$out"/{direct,shipping,copy}
for arm in shipping direct; do
    (
        tree=$(mktemp -d)
        trap 'rm -rf "$tree"' EXIT
        git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
        if [[ "$arm" == direct ]]; then
            python -B - "$tree/src/csharp/Wire.cs" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
guard = "transport is NetworkStream or WatchedStream)"
if source.count(guard) != 1:
    raise ValueError("expected one idle wait")
path.write_text(source.replace(guard, "transport is NetworkStream)"))
PY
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
    )
done
ln "$out/direct/Store" "$out/copy/Store"
bash "$root/first_fill/writer/growth/client.sh" "$out"
