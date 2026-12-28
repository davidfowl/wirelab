#!/usr/bin/env bash
# Separate observation of slot order. Apply only to build.sh's temporary trees.
set -euo pipefail
umask 077
work=$(realpath "${1:?output of build.sh}")
here=$(dirname "$0")
mkdir "$work/indexed"
for arm in stock clear; do
    tree="$work/$arm/tree"
    out="$work/indexed/$arm"
    (cd "$tree" && git apply --unidiff-zero -) < "$here/slots.patch"
    build=(dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers
        "-p:PathMap=$tree=/wirelab")
    "${build[@]}" -o "$out/weak"
    "${build[@]}" -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
        -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true -o "$tree/indexed"
    cp "$tree/indexed/Store" "$out/Probe"
    python -B - "$tree" "$out/weak/Http11.dll" <<'PY'
from pathlib import Path
import sys
from bench.deployment.footprint.first_fill.checked.native.build import compiler_input
if compiler_input(Path(sys.argv[1])).read_bytes() != Path(sys.argv[2]).read_bytes():
    raise ValueError("indexed probe inputs differ")
PY
done
