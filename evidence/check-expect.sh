#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
tmp=$(mktemp -d "$root/scratch/expect.XXXXXX")
lean lean/Expect.lean
for mutation in hint replay; do
    if [[ "$mutation" == hint ]]; then
        sed 's/| .hint => .wait/| .hint => if sent then .wait else .send/' lean/Expect.lean > "$tmp/Expect.lean"
    else
        sed 's/| .grant => if sent then .wait else .send/| .grant => .send/' lean/Expect.lean > "$tmp/Expect.lean"
    fi
    if lean "$tmp/Expect.lean" > "$tmp/$mutation" 2>&1; then exit 1; fi
    grep -q 'Expect.lean:.*error:' "$tmp/$mutation"
    grep -q 'Expect.sound.*sorryAx\|Expect.safe.*sorryAx' "$tmp/$mutation"
    echo "Lean rejected $mutation release rule"
done
