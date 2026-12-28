#!/usr/bin/env bash
set -euo pipefail
out=$(realpath -m "${1:?output directory}")
mkdir -p "$out/stock/jit"
module=bench.deployment.footprint
pin=$(python -B -c "from $module.first_fill.writer.reconnect.frames.scratch.edit import PIN; print(PIN)")
tree=$(mktemp -d)
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
(cd "$tree" && git apply -) < bench/deployment/footprint/counters.patch
python -B -m "$module.residency.reply.host" "$tree"
dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers \
    -r linux-x64 --self-contained -p:PublishAot=true -p:InvariantGlobalization=true \
    -p:CppCompilerAndLinker=g++ -p:ServerGarbageCollection=true "-p:PathMap=$tree=/wirelab" \
    -o "$tree/native"
python -B -c "
from pathlib import Path
import shutil, sys
from $module.first_fill.checked.native.build import compiler_input
shutil.copyfile(compiler_input(Path(sys.argv[1])), sys.argv[2])
" "$tree" "$out/stock/jit/Http11.dll"
cp "$tree/native/Store" "$out/stock/Probe"
