#!/usr/bin/env bash
# Run inside the temporary Lean build after BudgetGateIL is compiled.
set -euo pipefail
project=$(cd "$(dirname "$0")/.." && pwd)
src="$project/src/rattle/grant/src/lib.rt"
translate() {
    python "$project/verification/grant_contract.py" "$1" GrantSpec.lean
    lean -o GrantSpec.olean GrantSpec.lean
}
translate "$src"
lean "$project/lean/GrantBridge.lean"
sed '/ensures { seen < 16 → 102 ≤ status → status < 200 → result ≡ 0 }/d' "$src" > weak.rt
translate weak.rt
if lean "$project/lean/GrantBridge.lean" > weak.log 2>&1; then
    echo 'A missing hint clause went unnoticed' >&2
    exit 1
fi
grep -q 'GrantBridge.agreement.*sorryAx' weak.log || { cat weak.log; exit 1; }
cat > Ambiguous.lean <<'LEAN'
import GrantSpec
theorem ambiguous : grantSpec false 103 0 0 ∧ grantSpec false 103 0 2 := by simp [grantSpec]
#print axioms ambiguous
LEAN
lean Ambiguous.lean
echo 'Lean rejected agreement without the hint clause and checked two results for the same 103.'
translate "$src"
