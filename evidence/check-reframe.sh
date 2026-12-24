#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
work=$(mktemp -d "$root/scratch/reframe.XXXXXX")
cp lean/{Chunks,Writes,Reframe}.lean "$work"
cd "$work"
export LEAN_PATH="$PWD"
lean -o Chunks.olean Chunks.lean
lean -o Writes.olean Writes.lean
lean Reframe.lean > positive.log
cat positive.log
if grep -q sorryAx positive.log; then exit 1; fi
sed 's/(partition xs).flatten = xs/(partition xs).flatten.length = xs.length/' Reframe.lean > Count.lean
if lean Count.lean > negative.log 2>&1; then exit 1; fi
grep -q 'Reframe.both.*sorryAx' negative.log
grep -q 'rewrite' negative.log
echo 'Lean rejected replacing byte equality with length equality. The reverse witness preserves length and suffix.'
