import Std

-- One monotonic clock. The predecessor is identified by the accepted
-- seat's old lifetime, not by the minimum over all final send attempts.
def ordered (start first owner freed accepted verified : Nat) : Bool :=
  decide (start ≤ first ∧ first ≤ owner ∧ owner ≤ freed ∧
          freed ≤ accepted ∧ accepted ≤ verified)

def timely (start verified : Nat) : Bool :=
  decide (verified - start < 1000000000)

theorem missed (start first owner freed accepted verified : Nat)
    (h : ordered start first owner freed accepted verified = true)
    (late : first - start ≥ 1000000000 ∨ owner - start ≥ 1000000000 ∨
            freed - start ≥ 1000000000 ∨ accepted - start ≥ 1000000000) :
    timely start verified = false := by
  simp only [ordered, decide_eq_true_eq] at h
  simp only [timely, decide_eq_false_iff_not]
  omega

-- Floor the elapsed interval for Vigil, never the absolute endpoints.
theorem tick (start verified : Nat) (h : start ≤ verified) :
    (timely start verified = true ↔ (verified - start) / 1000000 ≤ 999) ∧
    (timely start verified = true ↔ verified < start + 1000000000) := by
  simp only [timely, decide_eq_true_eq]
  omega

def grade (arg : String) : IO String := do
  let some [start, first, owner, freed, accepted, verified] :=
      (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected six natural nanosecond timestamps")
  unless ordered start first owner freed accepted verified do
    throw (IO.userError "unordered turnover marks")
  return if timely start verified then "1" else "0"

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing turnover marks")
  let rows ← args.mapM grade
  for row in rows do IO.println row
