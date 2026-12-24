import PhaseClock
import ClockInput

namespace BloodSwitchClock

-- Assume monotone clock readings and a representable absolute deadline.
theorem agrees (start limit : Nat) (gaps : List Nat) (positive : 0 < limit)
    (_fits : start + limit < 2^64) (_sample : start + gaps.sum < 2^64) :
    expired (start + gaps.sum) (start + limit) = false ↔
      (PhaseClock.remaining limit gaps).isSome = true := by
  rw [PhaseClock.absolute _ positive]
  simp only [expired, decide_eq_false_iff_not]
  split <;> simp_all <;> omega

#print axioms agrees
end BloodSwitchClock
