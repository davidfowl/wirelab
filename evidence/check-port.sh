#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source env.sh
tmp=$(mktemp -d ../scratch/port.XXXXXX)
cp lean/{Authority,Port,ByteRanges}.lean "$tmp/"
cd "$tmp"
export LEAN_PATH=$PWD
lean -o Authority.olean Authority.lean
lean -o ByteRanges.olean ByteRanges.lean
lean Port.lean
sed 's/| none | some \[\] => defaultValue/| none => defaultValue\n  | some [] => some (defaultValue.getD 80)/' Port.lean > Changed.lean
if lean Changed.lean > result 2>&1; then exit 1; fi
grep -q 'Port.noDefault.*sorryAx' result
grep -q 'Port.permits.*sorryAx' result
echo 'Lean rejected silently choosing 80 for CONNECT without digits'
sed 's/status fs p t m = forbidden ↔/early fs p t m = forbidden ↔/;s/^  unfold status$/  unfold early status/' Port.lean > Early.lean
if lean Early.lean > result 2>&1; then exit 1; fi
grep -q 'Port.forbiddenIff.*sorryAx' result
if grep -q 'Port.sameGrant.*sorryAx' result; then exit 1; fi
echo 'Lean preserved the binary grant theorem and rejected 403 before Host validation'
