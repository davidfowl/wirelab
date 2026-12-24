#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
python evidence/check-teardown.py
export RATTLE_EXE=src/rattle/bazel-bin/wire
cmp "$RATTLE_EXE" "$RATTLE_EXE.verdict"
python -u -m tests.framing.regroup_checks
