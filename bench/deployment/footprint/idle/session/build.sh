#!/usr/bin/env bash
# Keep the existing toolchain, client, counters and native input checks.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
frames=bench/deployment/footprint/first_fill/writer/reconnect/frames
sed 's/^scratch=\$module.reconnect.frames.scratch$/scratch=bench.deployment.footprint.idle.session/' \
    "$frames/scratch/native/build.sh" > "$out/build.sh"
grep -Fxq 'scratch=bench.deployment.footprint.idle.session' "$out/build.sh"
bash "$out/build.sh" "$out"
