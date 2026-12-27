import Std

namespace Separation

-- All launches use the same number of requests. Compare integer CPU ns.
def clears (x y a b : Nat) : Bool :=
  decide (10 * max x y ≤ 9 * min a b ∧ max x y + (max a b - min a b) < min a b)

theorem allCopies (x y a b : Nat) (ok : clears x y a b = true) :
    ∀ c ∈ [x, y], ∀ d ∈ [a, b],
    10 * c ≤ 9 * d ∧ c + (max a b - min a b) < d := by
  unfold clears at ok
  simp only [decide_eq_true_eq] at ok
  intro c hc d hd
  simp only [List.mem_cons, List.not_mem_nil, or_false] at hc hd
  omega

example : clears 90 90 100 110 = false := by decide
example : clears 90 90 100 109 = true := by decide

end Separation

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [x, y, a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected two cached and two fresh CPU counts")
    IO.println (Separation.clears x y a b)
