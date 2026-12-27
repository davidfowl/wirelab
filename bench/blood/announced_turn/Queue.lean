import Std

namespace Announced

-- Natural nanoseconds in one monotonic clock domain, without rollover.
-- k counts places already freed by announced replies. With eight
-- waiters and no further voluntary departures the watch must retire
-- 8 - k owners individually, with decision indices 0 through 7 - k.
def lower (k since moved : Nat) : Nat :=
  max (since + 600000000) (moved + 400000000) + 50000000 + (7 - k) * 100000000

structure Schedule (k since moved : Nat) where
  partialTurn : 1 ≤ k ∧ k ≤ 7
  notice : Nat
  decision : Nat → Nat
  protectedOwner : since ≤ moved
  age : since + 600000000 ≤ notice
  quiet : moved + 400000000 ≤ notice
  confirmed : notice + 50000000 ≤ decision 0
  spaced : ∀ i, i < 7 - k → decision i + 100000000 ≤ decision (i + 1)

variable {k since moved : Nat}

theorem lastDecision (s : Schedule k since moved) :
    lower k since moved ≤ s.decision (7 - k) := by
  have steps (n : Nat) (within : n ≤ 7 - k) :
      s.notice + 50000000 + n * 100000000 ≤ s.decision n := by
    induction n with
    | zero => simpa using s.confirmed
    | succ i ih =>
      rw [Nat.succ_mul, ← Nat.add_assoc]
      exact Nat.le_trans (Nat.add_le_add_right (ih (by omega)) _) (s.spaced i within)
  have start := Nat.max_le_of_le_of_le s.age s.quiet
  exact Nat.le_trans (Nat.add_le_add_right (Nat.add_le_add_right start _) _) (steps _ (by omega))

-- Use the latest connect time for the whole burst. No FIFO assumption
-- is needed to show at least one miss. Identifying the peer needs a trace.
theorem threeOrFewer (s : Schedule k since moved) (refresh connect : Nat)
    (few : k ≤ 3) (fresh : refresh ≤ since) (quick : connect ≤ refresh + 50000000) :
    connect + 1000000000 ≤ s.decision (7 - k) := by
  have bound := lastDecision s
  unfold lower at bound
  omega

-- Both inequalities are necessary. Equality already exhausts one second.
theorem four (s : Schedule 4 since moved) (connect : Nat)
    (timely : s.decision 3 < connect + 1000000000) :
    since < connect + 50000000 ∧ moved < connect + 250000000 := by
  have bound : lower 4 since moved ≤ s.decision 3 := lastDecision s
  unfold lower at bound
  omega

end Announced

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [k, since, moved] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected count, idle stamp and move stamp")
    unless 1 ≤ k && k ≤ 7 && since ≤ moved do
      throw (IO.userError "expected 1–7 handovers and an owner idle by the move")
    IO.println (Announced.lower k since moved)
