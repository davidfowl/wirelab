#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
python evidence/case_index.py --check
python drain_checks.py
python line_checks.py
python evidence/check-line-control.py
