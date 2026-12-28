#!/usr/bin/env bash
set -euo pipefail
out=$(realpath "${1:?fresh output directory}")
module=bench.deployment.footprint.idle.retry
case ${2:-retry} in
    retry) ;;
    reload) module+=.reload ;;
    *) echo "expected retry or reload" >&2; exit 2 ;;
esac
native=bench/deployment/footprint/first_fill/writer/reconnect/frames/scratch/native
sed 's/^scratch=\$module\.reconnect\.frames\.scratch$/scratch='"$module"'/' \
    "$native/build.sh" > "$out/build.sh"
grep -Fxq "scratch=$module" "$out/build.sh"
bash "$out/build.sh" "$out"
