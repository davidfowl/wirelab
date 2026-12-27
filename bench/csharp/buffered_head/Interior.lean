import Std

-- Go starts after the go command and stops before reporting its wall
-- duration. Both are enclosed in span, measured on the controller's
-- monotonic clock. Assume equal rates and no timestamp uncertainty.
def inside (span wall a b : Nat) : Bool :=
  decide (wall ≤ span ∧ span - wall < a ∧ a < b ∧ b < wall)

theorem enclosed (span wall a b start stop : Nat)
    (duration : start + wall = stop) (covered : stop ≤ span)
    (observed : inside span wall a b = true) :
    start < a ∧ a < b ∧ b < stop := by
  simp only [inside, decide_eq_true_eq] at observed
  omega

-- Matched CPU between these two task reads is a lower bound on
-- CPU progress for that task. Assume cumulative counters are current.
theorem contribution (beginCpu first last endCpu : Nat)
    (h1 : beginCpu ≤ first) (h2 : first ≤ last) (h3 : last ≤ endCpu) :
    last - first ≤ endCpu - beginCpu := by omega

example : inside 101 100 1 99 = false := by decide
example : inside 101 100 2 99 = true := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [span, wall, a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected scope, duration and two sample times")
    IO.println (inside span wall a b)
