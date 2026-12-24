#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
(cd lean && LEAN_PATH=$PWD lean Cycle.lean)
./evidence/check-antt.sh
echo "Compatibility binaries from ./verify.sh compat"
Logging__LogLevel__Default=Warning RATTLE_EXE=src/rattle/compat python - <<'PY'
from tests.interop import DLL, RATTLE, server, check_pipeline, check_authority
for cmd,port in [(["dotnet",DLL],18090),(["comparison/blood-http/wire"],18091),([RATTLE],18092)]:
    with server(cmd,port):
        check_authority(port)
        check_pipeline(port)
PY
