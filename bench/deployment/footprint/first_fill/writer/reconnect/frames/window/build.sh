#!/usr/bin/env bash
# Reuse the exact growth build recipe. The scratch arm now contains
# the window edit. Do not share its output or archive with that run.
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
here=$(dirname "$0")
sed 's/^scratch=\$module.reconnect.frames.scratch$/scratch=$module.reconnect.frames.window/' \
    "$here/../scratch/native/build.sh" > "$out/build.sh"
grep -Fxq 'scratch=$module.reconnect.frames.window' "$out/build.sh"
bash "$out/build.sh" "$out"
