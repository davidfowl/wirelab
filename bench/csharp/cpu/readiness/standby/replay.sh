#!/usr/bin/env bash
# Reuse the same definitions, theorem and checker with the five standby windows.
set -euo pipefail
d=bench/csharp/cpu/readiness/standby
m=bench.csharp.cpu.readiness.standby
for capture in first final; do
    file="$d/$capture.jsonl.xz"
    python -m "$m.report" "$file"
    python -m "$m.trace" "$file" | lean -DwarningAsError=true --run "$d/../mixed/Backlog.lean" standby
done
