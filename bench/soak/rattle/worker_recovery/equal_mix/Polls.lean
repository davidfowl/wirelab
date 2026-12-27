import Std

-- The initial poll is unconditional. Before each additional poll,
-- quiet has already taken another sleep of at least 300 ms and the
-- five-second cutoff has not passed. The last response may be late.
inductive Start : Nat → Nat → Prop
  | first : Start 1 0
  | again (seen : Start n elapsed) (step : 300 ≤ delay)
      (within : elapsed + delay ≤ 5000) : Start (n+1) (elapsed+delay)

theorem interval (h : Start n elapsed) :
    1 ≤ n ∧ 300 * (n-1) ≤ elapsed ∧ elapsed ≤ 5000 := by
  induction h with
  | first => decide
  | again _ _ _ ih => omega

theorem bound (h : Start n elapsed) : 1 ≤ n ∧ n ≤ 17 := by
  have := interval h
  omega

-- Two candidate plans sharing the same total can disagree by
-- at most 16 poll widths. Exact byte counts cannot identify order.
theorem ambiguity (a : Start n t) (b : Start m s)
    (same : x + 50*n = y + 50*m) : x ≤ y + 800 ∧ y ≤ x + 800 := by
  have := bound a
  have := bound b
  omega

def fits (received planned : Nat) : Bool :=
  (List.range 17).any fun i => received == planned + 50*(i+1)

theorem agrees (received planned : Nat) :
    fits received planned = true ↔
      ∃ n : Nat, 1 ≤ n ∧ n ≤ 17 ∧ received = planned + 50*n := by
  simp only [fits, List.any_eq_true, List.mem_range, beq_iff_eq]
  constructor
  · rintro ⟨i, small, eq⟩
    exact ⟨i+1, by omega, by omega, eq⟩
  · rintro ⟨n, pos, small, eq⟩
    exact ⟨n-1, by omega, by omega⟩

example : fits 1050 1000 && fits 1850 1000 && !fits 1900 1000 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [received, planned] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected received,planned")
    IO.println (fits received planned)
