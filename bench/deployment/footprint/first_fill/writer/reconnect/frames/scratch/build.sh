#!/usr/bin/env bash
set -euo pipefail
umask 077
work=$(realpath "${1:?use the existing frames build directory}")
m=bench.deployment.footprint.first_fill.writer.reconnect.frames.scratch
pin=$(python -B -c "from $m.edit import PIN; print(PIN)")
tree="$work/scratch/tree"
mkdir -p "$work/scratch"
mkdir "$tree"
git archive "$pin" global.json Directory.Build.props src/csharp comparison/boundary/csharp | tar -xC "$tree"
python -B -m "$m.edit" "$tree"
(cd "$tree" && git apply -) < bench/deployment/footprint/counters.patch
dotnet publish "$tree/comparison/boundary/csharp" -c Release --disable-build-servers -o "$work/scratch/host"
