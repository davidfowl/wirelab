import Expect
import Std

namespace ContinueWait

-- Inputs come from the transport and the ordinary response parser. Timeout
-- means a quiet boundary with time left in the exchange. EOF is a failure.
inductive Input where
  | head (status : Nat)
  | timeout
  | failure
  deriving Repr, DecidableEq

-- 0 waits, 1 releases, 2 delivers a final response, 3 rejects.
abbrev Gate := Nat → Nat → Nat

def decision (status remaining : Nat) : Nat :=
  if 200 ≤ status ∧ status ≤ 599 then 2
  else if remaining = 0 then 3
  else if 102 ≤ status ∧ status < 200 then 0
  else if status = 100 then 1
  else 3

def Refines (gate : Gate) : Prop := ∀ s n, gate s n = decision s n

-- The first authorized release wins. A timeout does not use a response
-- slot. Map release to the single-use event in the original Expect model.
def events (gate : Gate) (n : Nat) : List Input → List Expect.Event
  | [] => []
  | .failure :: _ => [.terminal]
  | .timeout :: xs => .grant :: events gate n xs
  | .head s :: xs =>
    let action := gate s n
    if action = 0 then .hint :: events gate (n-1) xs
    else if action = 1 then .grant :: events gate (n-1) xs
    else [.terminal]

-- An independent description of prefixes authorizing the upload.
def permitted (n : Nat) : List Input → Prop
  | [] | .failure :: _ => False
  | .timeout :: _ => True
  | .head s :: xs => 0 < n ∧ (s = 100 ∨ (102 ≤ s ∧ s ≤ 199 ∧ permitted (n-1) xs))

theorem once (gate : Gate) (n : Nat) (xs : List Input) :
    Expect.emissions false (events gate n xs) ≤ 1 :=
  Expect.safe _

theorem exactly {gate : Gate} (h : Refines gate) (n : Nat) (xs : List Input) :
    Expect.emissions false (events gate n xs) = 1 ↔ permitted n xs := by
  unfold Refines at h
  induction xs generalizing n with
  | nil => simp [events, permitted, Expect.emissions]
  | cons x xs ih =>
    cases x with
    | failure => simp [events, permitted, Expect.emissions, Expect.decideStep]
    | timeout => simp [events, permitted, Expect.emissions, Expect.decideStep, Expect.once]
    | head s =>
      have hint : gate s n = 0 ↔ 102 ≤ s ∧ s ≤ 199 ∧ 0 < n := by
        rw [h]; unfold decision; repeat' first | split
        all_goals omega
      have grant : gate s n = 1 ↔ s = 100 ∧ 0 < n := by
        rw [h]; unfold decision; repeat' first | split
        all_goals omega
      simp only [events, permitted, hint, grant]
      by_cases more : permitted (n-1) xs <;> split <;>
        (try split) <;> simp [Expect.emissions, Expect.decideStep, Expect.once, ih, more] <;> omega

theorem lastSlot {gate : Gate} (ok : Refines gate) (s : Nat)
    (lo : 200 ≤ s) (hi : s ≤ 599) :
    gate 100 1 = 1 ∧ gate 100 0 = 3 ∧ gate s 0 = 2 := by
  unfold Refines at ok
  simp [ok, decision, lo, hi]

-- This is a different policy from the no-fallback fixture. A finite
-- timeout without a preceding 100 authorizes an upload on its own.
example : permitted 0 [.timeout, .head 100] ∧ ¬permitted 1 [.failure, .timeout] := by
  simp [permitted]

#print axioms once
#print axioms exactly
#print axioms lastSlot
end ContinueWait
