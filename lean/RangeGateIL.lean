import ByteRanges
import Selector
import RangeGateBytes
namespace RangeGateIL
open ByteRanges

def run (plan : Plan) (allowed : Bool) :=
  Selector.execute RangeGateBytes.code RangeGateBytes.token RangeGateBytes.cells (row plan) allowed.toNat 0

theorem lookup (plan : Plan) (allowed : Bool) :
    run plan allowed = some (status plan allowed) := by
  cases plan <;> cases allowed <;> rfl

theorem exact (n : Nat) (r : Request) (positive : n ≠ 0) (ok : valid r) :
    (run (classify (bounds n r).1 (bounds n r).2) true = some 206 ↔ satisfiable n r) := by
  rw [lookup, Option.some.injEq, single n r positive ok]

#print axioms lookup
#print axioms exact
end RangeGateIL
