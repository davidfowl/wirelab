#!/usr/bin/env bash
# Run in the isolated verification/prove.sh Lean build with its generated inputs.
set -euo pipefail
lean SwitchBoundary.lean
sed 's/then some r.2 else none/then some r.2 else some []/' SwitchBoundary.lean > EmptyOwner.lean
if lean EmptyOwner.lean > owner.log 2>&1; then
    echo "Accepted granting an empty stream after refusal" >&2
    exit 1
fi
for thm in exactOwner incomplete; do
    grep -q "SwitchBoundary.$thm.*sorryAx" owner.log || { head -24 owner.log; exit 1; }
done
echo "Lean rejected granting an empty stream on refusal or incomplete CRLF"
