import Std

-- Costs in ns. These are serialized update steps: a second sample
-- must read the first step's result. No atomicity or timing claim.
def old (before spent : Nat) : Nat :=
  before - before / 8 + min spent 400000 / 8

def confirm (before spent : Nat) : Nat :=
  let estimate := old before spent
  if before < 50000 ∧ estimate > 50000 then 50000 else estimate

def quick (estimate : Nat) : Prop := estimate ≤ 50000

-- Rounding the terms separately permits a residual of seven at the cap.
theorem rangeBound (before spent : Nat) (h : before ≤ 400007) :
    confirm before spent ≤ old before spent ∧ old before spent ≤ 400007 := by
  unfold confirm old
  dsimp
  split <;> omega

example : confirm 400007 400000 = 400007 := by decide

theorem changed (before spent : Nat) :
    confirm before spent ≠ old before spent ↔
      before < 50000 ∧ old before spent > 50000 := by
  unfold confirm
  dsimp
  split <;> omega

theorem oneSample (before spent : Nat) (h : before < 50000) :
    quick (confirm before spent) := by
  unfold quick confirm
  dsimp
  split <;> omega

-- At equality the old part contributes 43750. Integer division
-- gives 6250 for all samples from 50000 through 50007, inclusive.
theorem atBoundary (spent : Nat) :
    (confirm 50000 spent = 50000 ↔ 50000 ≤ spent ∧ spent ≤ 50007) ∧
    (quick (confirm 50000 spent) ↔ spent < 50008) := by
  simp [quick, confirm, old]
  omega

theorem small (spent : Nat) (h : spent ≤ 50000) :
    quick (confirm 50000 spent) :=
  (atBoundary spent).2.mpr (by omega)

theorem afterCrossing (before first second : Nat) (low : before < 50000)
    (cross : old before first > 50000) :
    confirm before first = 50000 ∧
    (¬quick (confirm (confirm before first) second) ↔ second ≥ 50008) := by
  have clipped : confirm before first = 50000 := by simp [confirm, low, cross]
  rw [clipped, (atBoundary second).2]
  omega

def grade (arg : String) : IO Nat := do
  let some [before, spent] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected two natural nanosecond values")
  return confirm before spent

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing cost samples")
  let results ← args.mapM grade
  for result in results do IO.println result
