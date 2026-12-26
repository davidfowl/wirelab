import Std

namespace IdleClock

-- #172. Elapsed ticks are nonnegative differences from one fixed origin.
-- Assume a monotone clock with constant positive frequency (ticks/second),
-- exact intermediate multiplication and representable converted samples.
-- These arithmetic lemmas do not establish timer delivery or socket identity.
def millis (ticks frequency : Nat) : Nat := ticks * 1000 / frequency

-- A 64-bit elapsed tick count fits after widening and scaling. This
-- excludes an intermediate overflow even when the final cast must fail.
theorem wide (ticks : Nat) (bound : ticks < 2^64) : ticks * 1000 < 2^128 := by
  omega

-- Subtract the two bit patterns modulo 2^64. The origin may be the
-- two's-complement encoding of a negative custom timestamp.
theorem epoch (origin ticks : Nat) (bound : ticks < 2^64) :
    ((origin + ticks) % 2^64 + 2^64 - origin % 2^64) % 2^64 = ticks := by
  omega

-- Independent floor specification, without division.
def whole (ticks frequency ms : Nat) : Prop :=
  ms * frequency ≤ ticks * 1000 ∧ ticks * 1000 < (ms + 1) * frequency

theorem floorSpec (ticks frequency ms : Nat) (positive : 0 < frequency) :
    millis ticks frequency = ms ↔ whole ticks frequency ms := by
  unfold millis whole
  constructor
  · rintro rfl
    exact ⟨Nat.div_mul_le_self _ _, (Nat.div_lt_iff_lt_mul positive).mp (Nat.lt_succ_self _)⟩
  · rintro ⟨lo, hi⟩
    exact Nat.div_eq_of_lt_le lo hi

-- The cheaper division is exact when there are k whole ticks per ms.
theorem fast (ticks frequency k : Nat) (hk : 0 < k) (rate : frequency = 1000 * k) :
    0 < frequency / 1000 ∧ millis ticks frequency = ticks / (frequency / 1000) := by
  subst frequency
  rw [Nat.mul_div_cancel_left k (by decide : 0 < 1000)]
  unfold millis
  rw [Nat.mul_comm 1000 k, Nat.mul_div_mul_right ticks k (by decide : 0 < 1000)]
  exact ⟨hk, rfl⟩

-- A scan at least 100 whole milliseconds later excludes every elapsed
-- duration up to and including 99 ms. Compare cross products exactly.
theorem elapsed (mark scan frequency : Nat) (positive : 0 < frequency)
    (eligible : millis mark frequency + 100 ≤ millis scan frequency) :
    99 * frequency < (scan - mark) * 1000 := by
  have start := ((floorSpec mark frequency _ positive).mp rfl).2
  have finish := ((floorSpec scan frequency _ positive).mp rfl).1
  have gap := Nat.mul_le_mul_right frequency eligible
  rw [Nat.add_mul, Nat.one_mul] at start
  rw [Nat.add_mul] at gap
  rw [Nat.sub_mul]
  omega

-- The old denominator floors the frequency first. At 1500 Hz it makes
-- the 70 ms between ticks 45 and 150 look like 105 ms.
theorem early :
    45 / (1500 / 1000) + 100 ≤ 150 / (1500 / 1000) ∧
    millis 45 1500 = 30 ∧ millis 150 1500 = 100 ∧
    millis 150 1500 < millis 45 1500 + 100 := by decide

-- At 100 Hz the old denominator is zero. Check the denominator itself:
-- Lean Nat division is total whereas .NET integer division by zero throws.
theorem coarse :
    100 / 1000 = 0 ∧ millis 9 100 = 90 ∧ millis 10 100 = 100 := by decide

-- At 1001 Hz a poll can fall between ticks. Whole milliseconds
-- represented by the sample can lag the timer's nominal firing time.
theorem between :
    millis 100 1001 = 99 ∧ millis 200 1001 = 199 := by decide

-- At nanosecond resolution the strict lower bound is attained to one tick.
theorem tight :
    millis 999999 1000000000 + 100 = millis 100000000 1000000000 ∧
    100000000 - 999999 = 99000001 := by decide

#print axioms epoch
#print axioms wide
#print axioms floorSpec
#print axioms fast
#print axioms elapsed
#print axioms early
#print axioms coarse
#print axioms between
#print axioms tight
end IdleClock
