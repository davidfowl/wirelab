import Std

-- In a non-leaf call both halves are nonempty. Only the upper call
-- stays on the original continuation. Preserve its exclusive endpoint.
theorem divide (i n : Nat) (h : 1 < n) :
    0 < n / 2 ∧ n / 2 < n ∧
    0 < n - n / 2 ∧ n - n / 2 < n ∧
    i + n / 2 < i + n ∧ i + n / 2 + (n - n / 2) = i + n := by
  omega

def caller (i n : Nat) : Nat :=
  if 1 < n then caller (i + n / 2) (n - n / 2) else i
termination_by n
decreasing_by omega

theorem lastLeaf (i n : Nat) (h : 0 < n) : caller i n + 1 = i + n := by
  rw [caller]
  split
  · rw [lastLeaf _ _ (by omega)]
    omega
  · omega
termination_by n
decreasing_by omega

theorem unique (workers index : Nat) (h : 0 < workers) :
    (index + 1 = workers) ↔ index = caller 0 workers := by
  have := lastLeaf 0 workers h
  omega

def main : IO Unit := do
  for n in [1:9] do
    IO.println s!"{n} {caller 0 n}"
