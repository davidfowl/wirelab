import Std

-- At index 0 record the first sleep start, at index 39 the last
-- suffix attempt. Each step needs at least one whole pause.
theorem remaining (t : Nat → Int) (pause : Int) (i n : Nat) (h : i ≤ n)
    (step : ∀ j, j < n → t j + pause ≤ t (j + 1)) :
    t i + (↑n - ↑i : Int) * pause ≤ t n := by
  induction n with
  | zero => have : i = 0 := by omega
            simp [this]
  | succ n ih =>
    by_cases done : i = n + 1
    · simp [done]
    have prev := ih (by omega) fun j hj => step j (by omega)
    have last := step n (by omega)
    rw [Int.natCast_succ, show (n : Int) + 1 - i = (n : Int) - i + 1 by omega, Int.add_mul, Int.one_mul]
    omega

-- The owner which makes the waiter possible need not be the first
-- client at any earlier round. Require the bound on every path.
theorem lost {Owner : Type} (t : Owner → Nat → Int) (pause finish deadline : Int)
    (i n : Nat) (h : i ≤ n)
    (step : ∀ c j, j < n → t c j + pause ≤ t c (j + 1))
    (late : ∀ c, deadline ≤ t c i + (↑n - ↑i : Int) * pause)
    (seat : ∃ c, t c n ≤ finish) : deadline ≤ finish := by
  obtain ⟨c, arrive⟩ := seat
  exact Int.le_trans (late c) (Int.le_trans (remaining (t c) pause i n h (step c)) arrive)

-- Independent implementation: first violation per owner, then the
-- last of those eight. 41 means at least one path stayed viable.
def firstLate (times : List Int) : Nat :=
  1 + times.zipIdx.findIdx (fun (t, i) => t + (39 - (i : Int)) * 30000000 >= 1000000000)

def main (args : List String) : IO Unit := do
  let [file] := args | throw (IO.userError "expected paths")
  for row in ← IO.FS.lines file do
    let owners := row.splitOn " "
    unless owners.length == 8 do throw (IO.userError "expected eight clients")
    let mut last := 0
    for data in owners do
      let some xs := (data.splitOn ",").mapM String.toInt? | throw (IO.userError "time")
      unless xs.length == 40 && (xs.zip xs.tail).all (fun (a,b) => a + 30000000 ≤ b) do
        throw (IO.userError "wrong pause or count")
      last := max last (firstLate xs)
    IO.println last
