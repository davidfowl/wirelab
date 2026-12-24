#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
python evidence/case_index.py --check
python -m tests.server.drain_checks
python -m tests.framing.line_checks
python evidence/check-line-control.py
