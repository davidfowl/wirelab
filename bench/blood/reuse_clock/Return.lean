import Std

namespace Reuse

-- Independent addition specification for the extra veto. Natural
-- nanoseconds assume comparable clocks and no u64 rollover.
def keep (used since now : Nat) : Bool :=
  decide (0 < used ∧ now < since + 400000000)

theorem elapsed (used since now : Nat) :
    (keep used since now = true) ↔
    (used ≠ 0 ∧ (now < since ∨ now - since < 400000000)) := by
  simp only [keep, decide_eq_true_eq]
  omega

-- If no peer leaves voluntarily, every admission needs its own turn
-- in an eight-place table. 'initial' is a lower bound on the FIRST
-- decision, not an observed acceptance or a client completion time.
theorem turns (decision : Nat → Nat) (initial gap count : Nat)
    (first : initial ≤ decision 0)
    (spaced : ∀ i, i < count → decision i + gap ≤ decision (i + 1)) :
    initial + count * gap ≤ decision count := by
  induction count with
  | zero => simpa using first
  | succ n ih =>
    rw [Nat.succ_mul, ← Nat.add_assoc]
    exact Nat.le_trans (Nat.add_le_add_right (ih fun i hi => spaced i (by omega)) _)
      (spaced n (by omega))

-- Even without the 50 ms confirmation, protecting the first owner
-- for 300 ms from a simultaneous arrival leaves no strict headroom.
theorem conflict (decision : Nat → Nat) (start : Nat)
    (waited : start + 300000000 ≤ decision 0)
    (spaced : ∀ i, i < 7 → decision i + 100000000 ≤ decision (i + 1)) :
    start + 1000000000 ≤ decision 7 := by
  have bound := turns decision _ _ 7 waited spaced
  omega

-- The candidate first checks eligibility after 400 ms of idle time,
-- then confirms after 50 ms. The refresh starts before any idle stamp.
theorem refreshed (decision : Nat → Nat) (refresh idle firstLook connect : Nat)
    (ordered : refresh ≤ idle)
    (age : idle + 400000000 ≤ firstLook)
    (confirm : firstLook + 50000000 ≤ decision 0)
    (spaced : ∀ i, i < 7 → decision i + 100000000 ≤ decision (i + 1))
    (queued : connect ≤ refresh + 150000000) :
    connect + 1000000000 ≤ decision 7 := by
  have bound := turns decision _ _ 7 confirm spaced
  omega

end Reuse

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [used, since, now] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected three unsigned samples")
    IO.println (Reuse.keep used since now)
