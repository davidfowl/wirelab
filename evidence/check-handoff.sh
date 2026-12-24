#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
lean lean/Handoff.lean
tmp=$(mktemp -d "$root/scratch/handoff.XXXXXX")
sed 's/| .start, 13 => .blankCR/| .start, 13 => .detached/' lean/Handoff.lean > "$tmp/Changed.lean"
if lean "$tmp/Changed.lean" > "$tmp/log" 2>&1; then exit 1; fi
grep -q 'Handoff.boundary.*sorryAx' "$tmp/log"
echo "Lean rejected transferring ownership before the LF"
cp lean/{Handoff,Relay}.lean "$tmp/"
cd "$tmp"
export LEAN_PATH="$PWD"
lean -o Handoff.olean Handoff.lean
lean Relay.lean > checked.log
cat checked.log
if grep -q sorryAx checked.log; then exit 1; fi
for mutation in 'later' 'later ++ r.2' 'r.2 ++ r.2 ++ later'; do
    sed "s/some (r.2 ++ later)/some ($mutation)/" Relay.lean > Mutant.lean
    if lean Mutant.lean > mutant.log 2>&1; then exit 1; fi
    grep -q 'Relay.twoHops.*sorryAx' mutant.log
    grep -q 'unsolved goals' mutant.log
    echo "Lean rejected output expression $mutation"
done
