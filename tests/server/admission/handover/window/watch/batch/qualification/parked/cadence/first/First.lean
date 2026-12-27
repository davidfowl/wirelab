import Std

namespace First

def threshold : Nat := 100000000

-- Only the full-table, empty-buffer path reaches the age test.
def ripe (admission sample : Nat) : Bool :=
  decide (threshold ≤ sample - admission)

-- If a first reply is held behind the watch, a long pause alone
-- can make it old enough to offer a handover.
theorem after (admission start stop sample : Nat)
    (a : admission ≤ start) (b : start + threshold ≤ stop)
    (c : stop ≤ sample) : ripe admission sample = true := by
  simp only [ripe, decide_eq_true_eq]
  omega

-- A delay before admission contributes nothing to the service clock.
theorem before (admission sample pause : Nat) :
    ripe (admission + pause) (sample + pause) = ripe admission sample := by
  have e : sample + pause - (admission + pause) = sample - admission := by omega
  simp [ripe, e]

theorem prompt (admission sample : Nat)
    (a : sample < admission + threshold) : ripe admission sample = false := by
  simp only [ripe, decide_eq_false_iff_not]
  unfold threshold at *
  omega

end First

def main (args : List String) : IO Unit := do
  for pair in args do
    let [a, b] := pair.splitOn "," | throw (IO.userError "expected admission,sample")
    let some accepted := a.toNat? | throw (IO.userError "bad admission")
    let some sample := b.toNat? | throw (IO.userError "bad sample")
    unless accepted ≤ sample ∧ sample < 2^64 do
      throw (IO.userError "clock outside range")
    IO.println (if First.ripe accepted sample then "eligible" else "early")
