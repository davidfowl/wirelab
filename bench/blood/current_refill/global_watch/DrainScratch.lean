import Std

-- A positive receive consumes one turn of the existing quota. No
-- receive is allowed to transfer more than the requested block.
def block : Nat := 8192
def quota : Nat := 16
def retain (cap : Nat) := if cap > block then 0 else cap

theorem retained (cap : Nat) : retain cap ≤ block := by
  unfold retain
  split <;> omega

theorem bounded (caps : List Nat) (limit : caps.length ≤ 4) :
    (caps.map retain).sum ≤ 32768 := by
  have h : (caps.map retain).sum ≤ caps.length * block := by
    clear limit
    induction caps with
    | nil => simp
    | cons a xs ih =>
      simp only [List.map_cons, List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
      rw [Nat.add_comm (retain a)]
      exact Nat.add_le_add ih (retained a)
  exact Nat.le_trans h (Nat.mul_le_mul_right block limit)

theorem drained (counts : List Nat) (limit : counts.length ≤ quota)
    (valid : ∀ n ∈ counts, n ≤ block) : counts.sum ≤ 131072 := by
  have h : counts.sum ≤ counts.length * block := by
    clear limit
    induction counts with
    | nil => simp
    | cons a xs ih =>
      simp only [List.forall_mem_cons] at valid
      simp only [List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
      rw [Nat.add_comm a]
      exact Nat.add_le_add (ih valid.2) valid.1
  exact Nat.le_trans h (Nat.mul_le_mul_right block limit)

def main : IO Unit := do
  for cap in [0, 1, 8191, 8192, 8193, 16384] do
    IO.println s!"{cap} {retain cap}"
