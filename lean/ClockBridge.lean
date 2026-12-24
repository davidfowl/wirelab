import ClockSpec
import PhaseClock

namespace ClockBridge

-- The transport treats a zero timeout as expired and never arms a zero timer.
def admit (n : Nat) : Option Nat := if n = 0 then none else some n

theorem unique (limit elapsed result : Nat) :
    clockSpec limit elapsed result ↔ result = limit - elapsed := by
  unfold clockSpec
  omega

-- The native function receives elapsed time since entry. The independent
-- phase spec instead debits each interval of progress in turn.
theorem agreement (limit : Nat) (positive : 0 < limit) (fits : limit < 2^64)
    (gaps : List Nat) (result : Nat) :
    clockSpec limit (min gaps.sum (2^64 - 1)) result ↔
      admit result = PhaseClock.remaining limit gaps := by
  rw [unique, PhaseClock.absolute _ positive]
  unfold admit
  split <;> split <;> simp <;> omega

-- In particular a timely read followed by a late wakeup cannot be admitted.
theorem late (limit : Nat) (fits : limit < 2^64) (before wait result : Nat)
    (due : limit ≤ before + wait)
    (checked : clockSpec limit (min (before + wait) (2^64 - 1)) result) :
    admit result = none := by
  rw [unique] at checked
  have : result = 0 := by omega
  simp [admit, this]

#print axioms unique
#print axioms agreement
#print axioms late
end ClockBridge
