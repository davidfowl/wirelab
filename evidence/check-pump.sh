#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
cd lean
export LEAN_PATH=$PWD
lean -o Writes.olean Writes.lean
lean Pump.lean
tmp=$(mktemp -d "$root/scratch/pump.XXXXXX")
sed 's/if clean \&\& left ≤/if true \&\& left ≤/' Pump.lean > "$tmp/Pump.lean"
if lean "$tmp/Pump.lean" > "$tmp/errors" 2>&1; then
    echo "Completion without validated trailers passed unexpectedly" >&2
    exit 1
fi
line=$(grep -n '· simp \[wire,h,Writes.interruption\]' Pump.lean | cut -d: -f1)
grep -q "Pump.lean:$line:.*error: unsolved goals" "$tmp/errors" || { head -15 "$tmp/errors"; exit 1; }
echo "Negative control passed: Lean rejected premature completion"
sed 's/| .chunked => ev == .trailerEnd/| .chunked => ev == .trailerEnd || ev == .eof/' Pump.lean > "$tmp/Download.lean"
if lean "$tmp/Download.lean" > "$tmp/download-errors" 2>&1; then
    echo "Chunked completion at EOF passed unexpectedly" >&2
    exit 1
fi
line=$(grep -n '· cases m <;> cases ev' Pump.lean | cut -d: -f1)
grep -q "Download.lean:$line:.*error:" "$tmp/download-errors" || { head -20 "$tmp/download-errors"; exit 1; }
echo "Negative control passed: Lean rejected EOF as a substitute for the trailer terminator"
