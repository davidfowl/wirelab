import Std

namespace FirstAccept

-- placement.direction uses signed subtraction. Formulate the same
-- decision without subtraction from a possibly smaller candidate.
def lower (c a b : Nat) : Bool :=
  decide (c + (max a b - min a b) < min a b)

theorem clear (c a b : Nat) : lower c a b = true ↔
    (c : Int) + Int.natAbs ((a : Int) - b) < a ∧ (c : Int) + Int.natAbs ((a : Int) - b) < b := by
  simp only [lower, decide_eq_true_eq]
  omega

theorem dropSpread (c a b : Nat) (h : lower c a b = true) : c < a ∧ c < b := by
  simp only [lower, decide_eq_true_eq] at h
  omega

-- A clear improvement getting a socket does not imply an improvement
-- in the first response, even with ordered events on each connection.
theorem handoff :
    let candidate := (10, 80)
    let baseline := (20, 50)
    let second := (23, 60)
    candidate.1 < candidate.2 ∧ baseline.1 < baseline.2 ∧ second.1 < second.2 ∧
    lower candidate.1 baseline.1 second.1 ∧
    ¬lower candidate.2 baseline.2 second.2 := by decide

#print axioms clear
end FirstAccept

-- One triple of process medians per argument. Recompute from integer
-- nanoseconds, with no rounding for display.
def main (args : List String) : IO Unit := do
  for arg in args do
    let some [c, a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected candidate and two controls")
    let spread := max a b - min a b
    IO.println (if FirstAccept.lower c a b then "lower"
                else if max a b + spread < c then "higher" else "unclear")
