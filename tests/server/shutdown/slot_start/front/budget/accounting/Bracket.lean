import Std

-- No assumption about the order of the two samples within a pause.
-- Check all four comparisons, independently of Python's sorted intervals.
def between (v a b : Nat) : Prop := (a ≤ v ∧ v ≤ b) ∨ (b ≤ v ∧ v ≤ a)
instance (v a b : Nat) : Decidable (between v a b) := by unfold between; infer_instance

def agrees (old new a b c d : Nat) : Bool :=
  decide (between old a b ∧ between new c d ∧ c < a ∧ c < b ∧ d < a ∧ d < b)

theorem brackets (old new a b c d : Nat) :
    agrees old new a b c d = true ↔
      min a b ≤ old ∧ old ≤ max a b ∧ min c d ≤ new ∧ new ≤ max c d ∧
      max c d < min a b := by
  simp only [agrees, decide_eq_true_eq, between]
  omega

theorem separated (old new a b c d : Nat) (h : agrees old new a b c d = true) :
    new < old := by
  rw [brackets] at h
  omega

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [old, new, a, b, c, d] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected two peaks and four status readings in bytes")
    IO.println (agrees old new a b c d)
