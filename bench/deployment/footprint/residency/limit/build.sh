#!/usr/bin/env bash
# Reuse the ordinary trial binaries. Only the diagnostics host is republished.
set -euo pipefail
pair=$(realpath -e "${1:?existing pair directory}")
out=$(realpath -m "${2:?fresh output directory}")
mkdir -p "$(dirname "$out")"
mkdir "$out"
mkdir -p "$out/stock/jit"
for file in client stock/Store stock/jit/Http11.dll; do
    cp "$pair/$file" "$out/$file"
    cmp "$pair/$file" "$out/$file"
done

module=bench.deployment.footprint
pin=$(python -B -c "from $module.first_fill.writer.reconnect.frames.scratch.edit import PIN; print(PIN)")
tree=$(mktemp -d)
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
(cd "$tree" && git apply -) < bench/deployment/footprint/counters.patch
# Recreate the original PDB path so even the debug-directory bytes match.
original=$(strings "$out/stock/jit/Http11.dll" | sed -n 's|/src/csharp/Http11/obj/Release/net11.0/Http11.pdb$||p')
[[ $original == /* && $original != *$'\n'* ]]
python -B -m "$module.residency.limit.config" "$tree"
dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers \
    -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
    -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true "-p:PathMap=$tree=$original" \
    -o "$tree/counters"
python -B -c "
from pathlib import Path
import sys
from $module.first_fill.checked.native.build import compiler_input
if compiler_input(Path(sys.argv[1])).read_bytes() != Path(sys.argv[2]).read_bytes():
    raise ValueError('different managed input to the diagnostic native compiler')
" "$tree" "$out/stock/jit/Http11.dll"
cp "$tree/counters/Store" "$out/stock/Probe"
