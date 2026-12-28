import Std

-- The first choice is sampled again before retirement. Equal stamps
-- in a recycled slot are indistinguishable in this model.
def same (slot stamp nextSlot nextStamp : Nat) : Bool :=
  slot == nextSlot && stamp == nextStamp

theorem confirmed (a b c d e f : Nat)
    (scan : same a b c d) (locked : same c d e f) :
    a = e ∧ b = f := by
  simp [same] at *
  omega

def deadline (first second a b c d : Nat) : Nat :=
  (if same a b c d then first else second) + 50000000

theorem restart (first second a b c d : Nat)
    (elapsed : first + 50000000 ≤ second) (changed : a ≠ c ∨ b ≠ d) :
    first + 100000000 ≤ deadline first second a b c d := by
  unfold deadline
  split
  · rename_i h
    simp [same] at h
    omega
  · omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [first,second,a,b,c,d] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected two clocks and two idle observations")
    IO.println s!"{deadline first second a b c d}"
