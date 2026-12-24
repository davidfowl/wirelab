import PhaseClock
import HandoffDecision

namespace SwitchDeadline
open Handoff HandoffDecision

-- The protocol gate has classified a complete head. A separate publication
-- decision charges all remaining elapsed time, including the final refill.
def publish (limit : Nat) (gaps : List Nat) (grant : Bool)
    (chunks : List Bytes) (later : Bytes) : Option Bytes :=
  (PhaseClock.remaining limit gaps).bind fun _ => Relay.transfer grant chunks later

open scoped Classical in
theorem exact {gate : Gate} (valid : Refines gate)
    (limit : Nat) (positive : 0 < limit) (gaps : List Nat)
    (tunnel : Bool) (status : Nat) (closing nominated : Bool)
    (lines : List (List Upgrade.Item)) (framed : Bool)
    (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) :
    publish limit gaps (gate tunnel status closing nominated (state lines) framed) chunks later =
      (if gaps.sum < limit ∧ authorized tunnel status closing nominated lines framed
       then some (early ++ later) else none) := by
  unfold publish
  rw [PhaseClock.absolute limit positive, owner valid tunnel status closing nominated lines framed fields chunks early later wire]
  by_cases h : gaps.sum < limit <;> simp [h]

-- Dropping just the final interval leaves all parsing and prefix proofs
-- intact, but allows publication at or beyond the deadline.
theorem lastGap (limit : Nat) (positive : 0 < limit) (gaps : List Nat) (last : Nat)
    (started : gaps.sum < limit) (expired : limit ≤ gaps.sum + last)
    (chunks : List Bytes) (later payload : Bytes)
    (accepted : Relay.transfer true chunks later = some payload) :
    publish limit gaps true chunks later = some payload ∧
    publish limit (gaps ++ [last]) true chunks later = none := by
  have elapsed (xs : List Nat) : (xs ++ [last]).sum = xs.sum + last := by
    induction xs with
    | nil => simp
    | cons a xs ih => simp [ih, Nat.add_assoc]
  unfold publish
  rw [PhaseClock.absolute limit positive, PhaseClock.absolute limit positive, elapsed]
  simp [started, Nat.not_lt.mpr expired, accepted]

#print axioms exact
#print axioms lastGap
end SwitchDeadline
