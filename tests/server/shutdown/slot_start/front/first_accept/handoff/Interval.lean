import Std

namespace Interval

-- All three observations are offsets from the successful accept on
-- the same slot. The theorem does not assume a continuation's queue time.
theorem split (before resumed session : Nat)
    (a : before ≤ resumed) (b : resumed ≤ session) :
    before + (resumed - before) + (session - resumed) = session := by omega

def most (before resumed session : Nat) : Bool :=
  decide (before + (session - resumed) < resumed - before)

theorem majority (before resumed session : Nat)
    (a : before ≤ resumed) (b : resumed ≤ session) :
    most before resumed session = true ↔ session < 2 * (resumed - before) := by
  simp only [most, decide_eq_true_eq]
  omega

-- Identical end-to-end delay cannot tell whether the await dominated.
example : most 1 8 10 ∧ ¬most 2 7 10 := by decide

#print axioms split
#print axioms majority

end Interval

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b, c] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected three clock offsets")
    if a > b || b > c then throw (IO.userError "unmatched interval")
    IO.println (if Interval.most a b c then "majority" else "other")
