import Std

namespace Lead

def interval := 100000000

def endAt (now original : Nat) :=
  if original ≤ now then 0
  else if original - now > interval then now + interval else original

theorem bound (now original : Nat) (live : now < original) :
    now < endAt now original ∧ endAt now original = min original (now + interval) := by
  unfold endAt interval
  by_cases h : original ≤ now
  · simp only [if_pos h]
    omega
  simp only [if_neg h]
  split <;> omega

theorem fits (now original : Nat) (fitsWord : original < 2^64) :
    endAt now original < 2^64 := by
  unfold endAt interval
  by_cases h : original ≤ now
  · simp only [if_pos h]
    omega
  simp only [if_neg h]
  split <;> omega

-- No 64-bit overflow in the only branch that computes the sum.
theorem addition (now original : Nat) (fitsWord : original < 2^64)
    (branch : original - now > interval) : now + interval < 2^64 := by
  unfold interval at *
  omega

-- A waiter can force two positive observations without any second
-- arrival. Neither poll consumes a client.
def readable (count : Nat) : Bool := decide (count > 0)

theorem ambiguous : (readable 1, readable 1) = (readable 2, readable 2) := by decide

-- Suppose the earlier report returns to the table at publication.
-- Sample absence before checking the live drain, while the marker
-- still protects and the drain lasts beyond the second sample.
theorem covered (seat claim publication finish : Nat)
    (order : seat ≤ claim) (active : claim < finish) :
    seat < publication ∨ (publication ≤ claim ∧ claim < finish) := by omega

example : ¬ (12 < 10 ∨ (10 ≤ 8 ∧ 8 < 110)) := by decide

end Lead

def main : IO Unit := do
  let w := Lead.interval
  for n in [1, 149000000000000, 2^64 - w - 2] do
    for original in [n-1, n, n+1, n+w-1, n+w, n+w+1] do
      IO.println s!"{n} {original} {Lead.endAt n original}"
  for n in [2^64 - 2, 2^64 - 1] do
    IO.println s!"{n} {2^64 - 1} {Lead.endAt n (2^64-1)}"
