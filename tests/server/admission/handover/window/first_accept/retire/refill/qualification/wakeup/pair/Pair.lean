import Std

namespace Pair

-- One tick here is one nanosecond. No subtraction on the server.
def interval : Nat := 100000000
def grace : Nat := 50000000
def look (first finished : Nat) := max (first + interval) finished
def turn (next finished : Nat) := max (next + grace) (finished + interval)

-- The two deadlines are the least times satisfying all four constraints.
theorem earliest (n f t u : Nat) :
    (look n f ≤ t ∧ turn t f ≤ u) ↔
    n + interval ≤ t ∧ f ≤ t ∧ t + grace ≤ u ∧ f + interval ≤ u := by
  unfold look turn
  omega

-- A late completion can recover up to one grace period. The prior
-- schedule waited a whole grace from completion to start observing.
theorem headroom (n f : Nat) (h : n + grace ≤ f) :
    (f + grace) - look n f = min grace (f - (n + grace)) := by
  unfold look interval grace at *
  omega

-- Compare two hypothetical schedules with identical additional delay d
-- after the timer expires. This is not a prediction of scheduler delay.
theorem saved (n f d : Nat) (h : n + grace ≤ f) :
    turn (look n f + d) f + min d (min grace (f - (n + grace))) =
    f + grace + d + grace := by
  unfold look turn interval grace at *
  omega

-- Both paired deadlines are representable for the sampled inputs.
theorem fits (n f t : Nat) (h : n ≤ f) (k : f ≤ t)
    (bound : t + interval < 2^64) :
    look n f < 2^64 ∧ turn t f < 2^64 := by
  unfold look turn interval grace at *
  omega

end Pair

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [n, f, t] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected three clock samples")
    unless n + Pair.grace ≤ f && f ≤ t && t + Pair.interval < 2^64 do
      throw (IO.userError "clock order or range")
    IO.println s!"{Pair.look n f} {Pair.turn t f}"
