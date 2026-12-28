#!/usr/bin/env bash
# Same pinned exports and compiler input check as the budget comparison.
set -euo pipefail
base=bench/deployment/footprint/residency/limit/build.sh
script=$(mktemp)
trap 'rm -f "$script"' EXIT
sed 's/residency.limit.config/residency.progress.host/' "$base" > "$script"
grep -Fq 'residency.progress.host' "$script"
bash "$script" "$@"
