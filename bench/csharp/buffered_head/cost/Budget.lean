import Std

-- a and b are isolated line costs normalized to the exchange sample
-- count. Assume equal remaining CPU r. This is a sensitivity question,
-- not an assumption needed by the observed paired CPU rule.
def impossible (maxStock minDirect minExchange : Nat) : Bool :=
  decide (10 * maxStock < 10 * minDirect + minExchange)

theorem cannotReach (maxStock minDirect minExchange a b r : Nat)
    (stock : a ≤ maxStock) (direct : minDirect ≤ b)
    (whole : minExchange ≤ a + r)
    (small : impossible maxStock minDirect minExchange = true) :
    9 * (a + r) < 10 * (b + r) := by
  simp only [impossible, decide_eq_true_eq] at small
  omega

-- Exact equality remains eligible. Changing r can defeat the conclusion.
example : impossible 10 5 50 = false := by decide
example : impossible 10 6 50 = true ∧ 10 * (6 + 39) ≤ 9 * (10 + 40) := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b, total] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected stock, direct and exchange CPU in common units")
    IO.println (impossible a b total)
