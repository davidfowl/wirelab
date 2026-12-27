import Std

-- The strict spread clause in Separation.clears, applied to matching
-- counts and nonnegative process CPU. No assumption of a stable host.
theorem impossible (a b x y : Nat) (wide : 2 * min a b ≤ max a b) :
    ¬ max x y + (max a b - min a b) < min a b := by
  omega

example : 0 + (200 - 100 : Nat) < 100 ↔ False := by decide
example : 0 + (199 - 100 : Nat) < 100 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "two CPU counts required")
    IO.println (decide (2 * min a b ≤ max a b))
