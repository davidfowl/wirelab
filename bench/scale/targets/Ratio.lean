import Std

namespace Scale

-- The pair is the numerator and denominator of the already reduced median.
def grade (n d : Nat) : String :=
  if 10 * n ≤ 9 * d then "lower" else if 11 * d ≤ 10 * n then "higher" else "tie"

theorem lower (n d : Nat) (positive : 0 < d) :
    grade n d = "lower" ↔ n < d ∧ d ≤ 10 * (d - n) := by
  unfold grade
  (repeat' split) <;> simp <;> omega

theorem higher (n d : Nat) (positive : 0 < d) :
    grade n d = "higher" ↔ d < n ∧ d ≤ 10 * (n - d) := by
  unfold grade
  (repeat' split) <;> simp <;> omega

example : grade 9 10 = "lower" ∧ grade 11 10 = "higher" := by decide
example : grade 90001 100000 = "tie" ∧ grade 109999 100000 = "tie" := by decide

end Scale

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [n, d] := (arg.splitOn "/").mapM String.toNat?
      | throw (IO.userError "expected a natural ratio")
    if d == 0 then throw (IO.userError "zero reference")
    IO.println (Scale.grade n d)
