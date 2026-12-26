import Std

namespace Worker

-- The isolated interval is inside the instrumented one. If the thread
-- CPU clock is monotone and earns at most one tick per elapsed tick,
-- the unknown CPU outside the inner interval is bounded by the padding.
def inner (duration padding delta : Nat) :=
  (delta - padding, min duration delta)

def outer (duration padding delta : Nat) :=
  (delta, min duration (delta + padding))

theorem inside (duration padding delta actual : Nat)
    (elapsed : actual ≤ duration) (monotone : actual ≤ delta)
    (rate : delta ≤ actual + padding) :
    (inner duration padding delta).1 ≤ actual ∧ actual ≤ (inner duration padding delta).2 := by
  unfold inner
  simp
  omega

theorem outside (duration padding delta actual : Nat)
    (elapsed : actual ≤ duration) (monotone : delta ≤ actual)
    (rate : actual ≤ delta + padding) :
    (outer duration padding delta).1 ≤ actual ∧ actual ≤ (outer duration padding delta).2 := by
  unfold outer
  simp
  omega

end Worker

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [kind, duration, padding, delta] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected kind,duration,padding,delta")
    let f := if kind == 0 then Worker.inner else Worker.outer
    let (lo, hi) := f duration padding delta
    IO.println s!"{lo} {hi}"
