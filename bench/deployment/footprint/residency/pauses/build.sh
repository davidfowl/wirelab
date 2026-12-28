#!/usr/bin/env bash
# Keep the same host, counters and managed input checks as the limit build.
set -euo pipefail
source_build=bench/deployment/footprint/residency/limit/build.sh
script=$(mktemp)
trap 'rm -f "$script"' EXIT
python -B - "$source_build" "$script" <<'PY'
from pathlib import Path
import sys

build = Path(sys.argv[1]).read_text()
flag = "-p:PublishAot=true"
if build.count(flag) != 1 or "EventSourceSupport" in build:
    raise ValueError("expected one Native AOT publish without a tracing override")
Path(sys.argv[2]).write_text(build.replace(flag, flag + " -p:EventSourceSupport=true"))
PY
bash "$script" "$@"
