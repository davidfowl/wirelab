import Std

namespace StopPhases

-- #128. Elapsed nanoseconds since the stop command. The first stamp
-- strictly over budget identifies the end of the interval to inspect.
-- The length is the sentinel when the whole trace met the limit.
def firstLate : List Nat → Nat → Nat
  | [], _ => 0
  | t :: ts, budget => if budget < t then 0 else firstLate ts budget + 1

-- Independent characterization by a prefix and its next element.
-- Only the caller can establish that these observations share a clock
-- and follow the actual shutdown order. The theorem needs neither premise.
def Cut (ts : List Nat) (budget i : Nat) : Prop :=
  i ≤ ts.length ∧ (∀ t ∈ ts.take i, t ≤ budget) ∧
    (∀ t, ts[i]? = some t → budget < t)

theorem agreement (ts : List Nat) (budget i : Nat) :
    firstLate ts budget = i ↔ Cut ts budget i := by
  induction ts generalizing i with
  | nil => simp [firstLate, Cut, eq_comm]
  | cons t ts ih =>
    cases i with
    | zero => simp [firstLate, Cut]
    | succ i =>
      by_cases h : budget < t
      · simp [firstLate, Cut, h, Nat.not_le.mpr h]
      · simp [firstLate, Cut, h, Nat.le_of_not_lt h, ih]

theorem atLimit (ts : List Nat) (budget : Nat) :
    firstLate (budget :: ts) budget = firstLate ts budget + 1 := by
  simp [firstLate]

theorem onTime (ts : List Nat) (budget : Nat) :
    firstLate ts budget = ts.length ↔ ∀ t ∈ ts, t ≤ budget := by
  rw [agreement]
  simp [Cut, List.getElem?_eq_none (Nat.le_refl ts.length)]

-- Two ordered traces with the same writer and join timestamps. Moving
-- just the slot release from 1.9 s to 2.1 s moves the crossing from the
-- second interval to the first. These are examples, not measured times.
theorem endpointsInsufficient (guess : Nat → Nat → Nat → Nat) :
    ¬ (∀ write release join budget : Nat, write ≤ release → release ≤ join →
      guess write join budget = firstLate [write, release, join] budget) := by
  intro correct
  have a := correct 1000000000 1900000000 2200000000 2000000000 (by decide) (by decide)
  have b := correct 1000000000 2100000000 2200000000 2000000000 (by decide) (by decide)
  have wrong : (2 : Nat) = 1 := a.symm.trans b
  exact (by decide : (2 : Nat) ≠ 1) wrong

#print axioms agreement
#print axioms atLimit
#print axioms onTime
#print axioms endpointsInsufficient
end StopPhases
