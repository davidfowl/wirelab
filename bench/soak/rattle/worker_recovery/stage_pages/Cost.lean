import Std

/- Each period has eight uploads and the same other work.
   Signed deltas are staged minus guarded active server CPU in ns.
   All checks here use sums before division or rounding. -/
def robust (a b c : Int) : Bool :=
  decide (a + b + c > max a (max b c))

theorem robust_iff (a b c : Int) :
    robust a b c = true ↔ a + b > 0 ∧ a + c > 0 ∧ b + c > 0 := by
  simp only [robust, decide_eq_true_eq]
  omega

theorem sign (a b c : Int) (stable : robust a b c = true) :
    a + b + c > 0 := by
  rw [robust_iff] at stable
  omega

example : robust 4 5 (-3) = true := by decide
example : robust 10 1 (-1) = false := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [g0,g1,g2,s0,s1,s2] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected two CPU triples")
    let a := s0-g0
    let b := s1-g1
    let c := s2-g2
    IO.println s!"{a+b+c} {robust a b c} {robust (-a) (-b) (-c)}"
