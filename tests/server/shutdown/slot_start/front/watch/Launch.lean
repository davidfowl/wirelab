import Std

namespace Launch

-- Moving work across the send boundary can reverse the result.
theorem trade (before wait before' wait' : Nat)
    (faster : wait' < wait) :
    before' + wait' < before + wait ↔ before' < before + (wait - wait') := by
  omega

example : 70 < (90 : Nat) ∧ 115 + 70 > (80 : Nat) + 90 := by decide

-- Odd batches give integer medians. Do not add medians across clocks.
def lower (candidate a b : Nat) : Bool :=
  decide (candidate + (max a b - min a b) < min a b)

theorem both (x a b : Nat) :
    lower x a b = true ↔ x + (max a b - min a b) < a ∧ x + (max a b - min a b) < b := by
  unfold lower
  simp only [decide_eq_true_eq]
  omega

theorem ordered (x a b : Nat) (h : lower x a b = true) : x < a ∧ x < b := by
  rw [both] at h
  omega

example : lower 80 90 100 = false := by decide
example : lower 79 90 100 = true := by decide

end Launch

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [x, a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected three natural medians")
    IO.println (Launch.lower x a b)
