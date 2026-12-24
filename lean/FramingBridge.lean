import FrameSpec
import Observed

namespace FramingBridge
open Wire
set_option maxHeartbeats 1800000

def permits (r : Role) (t : Transfer) (l : Length) (n : Nat) :=
  frameSpec (Selector.role r) (Selector.transfer t) (Selector.length l) n

theorem meaning (r t l n) : permits r t l n ↔ n = Selector.mode (Wire.decide r t l) := by
  cases r <;> cases t <;> cases l <;>
    simp [permits,frameSpec,Selector.role,Selector.transfer,Selector.length,
      Selector.mode,Wire.decide]

theorem agreement (r t l n) :
    permits r t l n ↔
      Selector.execute Observed.code Observed.token Observed.table
        (Selector.role r) (Selector.transfer t) (Selector.length l) = some n := by
  rw [meaning,Observed.selectorCorrect,Option.some.injEq,eq_comm]

theorem noRequestEof (t l) : ¬ permits .request t l 3 := by
  rw [meaning]
  cases t <;> cases l <;> decide

theorem conflictingFields (r t l n) (body : r = Role.request ∨ r = Role.response)
    (ht : t ≠ Transfer.absent) (hl : l ≠ Length.absent) (h : permits r t l n) :
    n = 5 := by
  rw [meaning,Wire.conflict r t l body ht hl] at h
  exact h

theorem handoff (code t l n) (lo : 200 ≤ code) (hi : code < 300) :
    permits (responseRole false true code) t l n ↔ n = 4 := by
  rw [meaning,tunnel code lo hi]; rfl

#print axioms meaning
#print axioms agreement
#print axioms noRequestEof
#print axioms conflictingFields
#print axioms handoff
end FramingBridge
