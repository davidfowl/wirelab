import LineSpec
import StrictLineIL

namespace LineBridge
open StrictLine
set_option maxHeartbeats 1500000

-- Every octet has exactly one permitted action, in both scanner states.
theorem unique (b : Octet) (after : Bool) (action : Nat) :
    lineSpec b.val after action ↔ action = decision b after := by
  unfold lineSpec decision classify
  cases after <;> simp <;> (repeat' split) <;> omega

theorem agreement (b : Octet) (after : Bool) (action : Nat) :
    lineSpec b.val after action ↔ StrictLineIL.run b after = some action := by
  rw [unique,StrictLineIL.lookup,Option.some.injEq,eq_comm]

theorem scanner (step : Table) (contract : ∀ b a, lineSpec b.val a (step b a))
    (cap : Nat) (src content tail : Bytes) :
    feed step cap (.scan []) src = .done content tail ↔ grammar cap src content tail := by
  have eq : step = decision := by
    funext b a
    exact (unique _ _ _).mp (contract b a)
  rw [eq,StrictLine.exact]

theorem delimiter (step : Table) (contract : ∀ b a, lineSpec b.val a (step b a))
    (x y rest : Bytes) :
    feed step 0 (feed step 0 (.scan []) x) y = .done [] rest ↔
      x ++ y = 13 :: 10 :: rest := by
  rw [← StrictLine.split,scanner step contract]
  simp [grammar]

#print axioms unique
#print axioms agreement
#print axioms scanner
#print axioms delimiter
end LineBridge
