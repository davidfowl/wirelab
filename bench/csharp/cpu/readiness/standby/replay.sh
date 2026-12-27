#!/usr/bin/env bash
# Reuse the same definitions, theorem and checker with the five standby windows.
set -euo pipefail
d=bench/csharp/cpu/readiness/standby
m=bench.csharp.cpu.readiness.standby
temporary=$(mktemp -d)
trap 'rm -rf -- "$temporary"' EXIT
python - "$d" "$temporary" <<'PY'
from pathlib import Path
import sys

source = (Path(sys.argv[1]).parent / "mixed/Backlog.lean").read_text()
anchor = "if i % 5 == 4 then 2000000000 else 500000000"
if source.count(anchor) != 1:
    raise ValueError("review the mixed schedule")
windows = "if i % 5 == 0 then 2000000000 else if i % 5 == 4 then 6000000000 else 500000000"
(Path(sys.argv[2]) / "Backlog.lean").write_text(source.replace(anchor, windows))
PY
for capture in first final; do
    file="$d/$capture.jsonl.xz"
    python -m "$m.report" "$file"
    python -m "$m.trace" "$file" | lean -DwarningAsError=true --run "$temporary/Backlog.lean"
done
