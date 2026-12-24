import HandoffDecision

namespace ConnectPolicy
open Handoff HandoffDecision

-- This option applies to the final head only. A closing interim response
-- ends the exchange before a candidate final head can reach this gate.
def veto (tunnel : Bool) (status : Nat) (closing allow : Bool) :=
  closing && !(allow && tunnel && 200 ≤ status && status < 300)

theorem unchanged (t : Bool) (s : Nat) (c a : Bool)
    (outside : a = false ∨ t = false ∨ s < 200 ∨ 300 ≤ s) :
    veto t s c a = c := by
  cases t <;> cases c <;> cases a <;> simp_all [veto] <;> omega

theorem policy {gate : Gate} (valid : Refines gate)
    (t : Bool) (s : Nat) (c a n : Bool) (k : Nat) (f : Bool) :
    gate t s (veto t s c a) n k f = true ↔
      if t then 200 ≤ s ∧ s < 300 ∧ (c = false ∨ a = true)
      else c = false ∧ s = 101 ∧ n = true ∧ k = 1 ∧ f = false := by
  rw [valid]
  cases t <;> cases c <;> cases a <;> simp [veto] <;> omega

-- The effective decision makes the setting explicit. It accepts raw close
-- as input, before a client can apply the compatibility exception.
abbrev Decision := Bool → Nat → Bool → Bool → Bool → Nat → Bool → Bool

def Matches (accepts : Decision) : Prop :=
  ∀ t s c a n k f, accepts t s c a n k f = true ↔
    if t then 200 ≤ s ∧ s < 300 ∧ (c = false ∨ a = true)
    else c = false ∧ s = 101 ∧ n = true ∧ k = 1 ∧ f = false

open scoped Classical in
theorem switchOwner {accepts : Decision} (valid : Matches accepts)
    (t : Bool) (s : Nat) (c a n : Bool) (lines : List (List Upgrade.Item)) (f : Bool)
    (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) :
    Relay.transfer (accepts t s c a n (state lines) f) chunks later =
      (if (if t then 200 ≤ s ∧ s < 300 ∧ (c = false ∨ a = true)
           else c = false ∧ s = 101 ∧ n = true ∧ Upgrade.values lines.flatten = [true] ∧ f = false)
       then some (early ++ later) else none) := by
  unfold Matches at valid
  simp [Relay.transfer, Relay.pumpFlat, wire, boundary, valid, classified]

#print axioms switchOwner

theorem owner {gate : Gate} (valid : Refines gate)
    (s : Nat) (c a n : Bool) (lines : List (List Upgrade.Item)) (f : Bool)
    (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) :
    Relay.transfer (gate true s (veto true s c a) n (state lines) f) chunks later =
      (if 200 ≤ s ∧ s < 300 ∧ (c = false ∨ a = true) then some (early ++ later) else none) := by
  simp [Relay.transfer, Relay.pumpFlat, wire, boundary, policy valid]

#print axioms unchanged
#print axioms policy
#print axioms owner
end ConnectPolicy
