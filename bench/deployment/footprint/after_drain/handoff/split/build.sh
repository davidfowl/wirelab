#!/usr/bin/env bash
# Build ordinary hosts or a separate pair with GC sampling commands.
set -euo pipefail
umask 077
out=$(realpath "${1:?new output directory}")
here=bench/deployment/footprint/after_drain/handoff
pin=3623a4994743fb2afbbf3389222076139e9ce803
if [[ $# -gt 2 || (${2:-} != "" && ${2:-} != --counters) ]]; then exit 2; fi
mkdir "$out"
for arm in stock scoped; do
    tree="$out/$arm/tree"
    mkdir -p "$tree"
    git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
    if [[ $arm == scoped ]]; then
        (cd "$tree" && git apply -) < "$here/direct.patch"
    fi
    if [[ ${2:-} == --counters ]]; then
        (cd "$tree" && git apply -) < "$here/../../counters.patch"
    fi
    build=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        "-p:PathMap=$tree=/wirelab")
    "${build[@]}" -o "$out/$arm/jit"
    "${build[@]}" -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true -o "$tree/ordinary"
    cp "$tree/ordinary/Store" "$out/$arm/Store"
    python -B -m bench.deployment.footprint.first_fill.writer.inputs "$tree" "$out/$arm"
done
python -B -c 'from pathlib import Path; import sys
from bench.deployment.footprint.accepts.timing import build_close
build_close(Path(sys.argv[1]))' "$out"
