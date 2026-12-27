import Std

namespace Refill

def live (now retry cutoff : Nat) : Bool := decide (retry ≤ now ∧ now < cutoff)

theorem room (now retry cutoff : Nat) (ok : live now retry cutoff = true) :
    retry ≤ now ∧ 0 < cutoff - now := by
  simp [live] at ok
  omega

theorem empty (now retry cutoff : Nat) (miss : cutoff ≤ retry) :
    live now retry cutoff = false := by
  simp [live]
  omega

-- A successful accept can install an earlier header deadline. The
-- original timer and current group budget do not suffice on their own.
theorem refresh (newDeadline cutoff revisit : Nat) :
    min newDeadline (min cutoff revisit) ≤ newDeadline := by omega

example : min 100 (min 75 10) > 4 := by decide

-- Earlier admission saves time only if the following interval doesn't
-- consume it. Make that extra cost explicit when comparing schedules.
theorem service (a b s t : Nat) (early : a ≤ b) (as' : a ≤ s) (bt : b ≤ t) :
    s ≤ t ↔ s - a ≤ b - a + (t - b) := by omega

end Refill

def main : IO Unit := do
  for n in [1, 149000000000000, 2^64 - 2] do
    for retry in [n-1, n, n+1] do
      for stop in [n-1, n, n+1] do
        IO.println s!"{n} {retry} {stop} {Refill.live n retry stop}"
