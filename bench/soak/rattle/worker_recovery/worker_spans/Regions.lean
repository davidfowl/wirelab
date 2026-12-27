import Std

/- First quiet RSS is fixed. At most the positive net growth in
   the selected mapping class can be removed in this sensitivity
   calculation. No assumption about what Linux will unmap. -/
def gap (first later before after : Nat) : Nat :=
  later - 11 * first / 10 - (after - before)

theorem unavoidable (first later before after : Nat) :
    0 < gap first later before after ↔
      ∀ k : Nat, k ≤ after - before → 11 * first < 10 * (later - k) := by
  unfold gap
  constructor
  · intro h k hk
    omega
  · intro h
    specialize h (after - before) (by omega)
    omega

example : gap 1000 1100 50 30 = 0 := by decide
example : gap 1000 1141 50 90 = 1 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a,b,x,y] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected first,later,before,after")
    IO.println (gap a b x y)
