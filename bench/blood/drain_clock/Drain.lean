import Std

namespace Drain

-- Natural nanoseconds on one monotonic clock. Of eight waiting peers,
-- exactly one gets the released place. The other seven require separate
-- watcher decisions 0 through 6, with no further voluntary departures.
def lower (idle release interval : Nat) : Nat :=
  max (idle + 600000000) (release + 400000000) + 50000000 + 6 * interval

structure Schedule (idle release interval : Nat) where
  notice : Nat
  decision : Nat → Nat
  age : idle + 600000000 ≤ notice
  quiet : release + 400000000 ≤ notice
  confirmed : notice + 50000000 ≤ decision 0
  spaced : ∀ i, i < 6 → decision i + interval ≤ decision (i + 1)

variable {idle release interval : Nat}

theorem lastDecision (s : Schedule idle release interval) :
    lower idle release interval ≤ s.decision 6 := by
  have steps (n : Nat) (within : n ≤ 6) :
      s.notice + 50000000 + n * interval ≤ s.decision n := by
    induction n with
    | zero => simpa using s.confirmed
    | succ i ih =>
      rw [Nat.succ_mul, ← Nat.add_assoc]
      exact Nat.le_trans (Nat.add_le_add_right (ih (by omega)) _) (s.spaced i within)
  have start := Nat.max_le_of_le_of_le s.age s.quiet
  exact Nat.le_trans (Nat.add_le_add_right (Nat.add_le_add_right start _) _) (steps 6 (by decide))

-- Equality misses the strict budget. A smaller lower bound leaves the
-- outcome open because actual scheduling and response delivery can lag.
theorem boundary (latest : Nat) :
    latest + 1000000000 ≤ lower idle release 50000000 ↔
      latest + 50000000 ≤ idle ∨ latest + 250000000 ≤ release := by
  unfold lower
  omega

-- Whichever peer needs the last decision, its connect is at most latest.
theorem unavoidableMiss (s : Schedule idle release 50000000)
    (connect latest verified : Nat) (inBurst : connect ≤ latest)
    (lateIdle : latest + 50000000 ≤ idle) (after : s.decision 6 ≤ verified) :
    connect + 1000000000 ≤ verified := by
  have miss := (boundary (idle := idle) (release := release) latest).mpr (Or.inl lateIdle)
  have bound := lastDecision s
  omega

-- With the initial 50 ms confirmation unchanged, two 25 ms gaps
-- provide a 50 ms separation. This does not assert a runtime cadence.
theorem twoSteps (s : Schedule idle release 25000000) (i : Nat) (within : i + 2 ≤ 6) :
    s.decision i + 50000000 ≤ s.decision (i + 2) := by
  have first := s.spaced i (by omega)
  have second := s.spaced (i + 1) (by omega)
  change s.decision (i + 1) + 25000000 ≤ s.decision (i + 2) at second
  omega

end Drain

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [idle, release, interval] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected idle stamp, release stamp and interval in ns")
    IO.println (Drain.lower idle release interval)
