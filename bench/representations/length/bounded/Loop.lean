import Decimal
import LoopBytes

-- Model one iteration of the matched x86-64 loop. The rejected branch
-- returns none. The second comparison chooses which accumulator survives.
namespace BoundedLoop
open LoopBytes
def accepts (b : Nat) : Prop := (b + 256 - offset) % 256 ≥ threshold
instance (b : Nat) : Decidable (accepts b) := by unfold accepts; infer_instance

def candidate (n b : Nat) := b + (n + n * scale) * factor - zero

def step (n b : Nat) : Option Nat :=
  if accepts b then some (if n < cutoff then candidate n b else n) else none

theorem digit (b : Nat) (byte : b < 256) : accepts b ↔ Decimal.valid b := by
  unfold accepts offset threshold Decimal.valid
  omega

-- After the first excess, LEA still computes a candidate before CMOV.
-- Neither that unused candidate nor any intermediate needs to wrap.
def bound := 10 * Decimal.limit + 9
theorem safe (n b : Nat) (h : n ≤ bound) (d : Decimal.valid b) :
    zero ≤ b ∧ n + n * scale < 2^64 ∧ b + (n + n * scale) * factor < 2^64 := by
  unfold Decimal.valid at d
  unfold bound Decimal.limit at h
  unfold zero scale factor
  omega

theorem same (n b : Nat) (byte : b < 256) : step n b = Decimal.step n b := by
  by_cases d : Decimal.valid b
  · have small : n < cutoff ↔ n ≤ Decimal.limit := by unfold cutoff Decimal.limit; omega
    unfold step Decimal.step
    rw [if_pos ((digit b byte).mpr d), if_pos d]
    by_cases h : n ≤ Decimal.limit
    · rw [if_pos (small.mpr h), if_pos h]
      unfold Decimal.valid at d
      rw [Decimal.appendExact _ _ h (by omega)]
      unfold candidate scale factor zero
      congr 1
      omega
    · rw [if_neg (mt small.mp h), if_neg h]
  · simp [step, Decimal.step, digit b byte, d]

theorem invariant (n b k : Nat) (h : n ≤ bound) (byte : b < 256) (ok : step n b = some k) :
    k ≤ bound := by
  unfold step at ok
  split at ok
  next d =>
    have v := (digit b byte).mp d
    unfold Decimal.valid at v
    unfold candidate scale factor zero cutoff at ok
    unfold bound Decimal.limit at *
    split at ok <;> simp only [Option.some.injEq] at ok <;> omega
  next => contradiction

#print axioms digit
#print axioms safe
#print axioms same
#print axioms invariant
end BoundedLoop
