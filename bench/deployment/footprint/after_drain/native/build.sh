#!/usr/bin/env bash
# Build the uninstrumented store first. Both weak runs use the same instrumented IL.
set -euo pipefail
umask 077
out=$(realpath "${1:?fresh work directory}")
here=bench/deployment/footprint/after_drain
pin=3623a4994743fb2afbbf3389222076139e9ce803
mkdir "$out"
for arm in stock clear; do
    tree="$out/$arm/tree"
    mkdir -p "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == clear ]]; then
        (cd "$tree" && git apply --unidiff-zero -) < "$here/clear.patch"
    fi
    build=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        "-p:PathMap=$tree=/wirelab")
    publish=("${build[@]}" -r linux-x64 --self-contained -p:PublishAot=true
        -p:InvariantGlobalization=true -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true)
    "${build[@]}" -o "$out/$arm/jit"
    "${publish[@]}" -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$out/$arm/Store"
    python -B -m bench.deployment.footprint.first_fill.writer.inputs "$tree" "$out/$arm"

    (cd "$tree" && git apply -) < "$here/../counters.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$here/stop.patch"
    (cd "$tree" && git apply --unidiff-zero -) < "$here/native/observe.patch"
    cp "$here/native/Weak.cs.in" "$tree/src/csharp/Http11/Weak.cs"
    "${build[@]}" -o "$out/$arm/weak"
    "${publish[@]}" -o "$tree/observed"
    cp "$tree/observed/Store" "$out/$arm/Probe"
    python -B - "$tree" "$out/$arm/weak/Http11.dll" <<'PY'
from pathlib import Path
import sys
from bench.deployment.footprint.first_fill.checked.native.build import compiler_input
if compiler_input(Path(sys.argv[1])).read_bytes() != Path(sys.argv[2]).read_bytes():
    raise ValueError("weak probe inputs differ")
PY
done
python -B -m bench.deployment.smallest.client "$out/load"
