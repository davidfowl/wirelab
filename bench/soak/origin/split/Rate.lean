import Std

namespace SplitClock

-- #521. The two clocks measure the same elapsed interval. Independent evidence
-- must justify each rate limit. Reading errors and transit are charged separately.
def scale : Nat := 1000000000

-- Both signs of |elapsed - reference| * scale ≤ rate * reference.
def Within (reference elapsed rate : Nat) : Prop :=
  scale * elapsed ≤ scale * reference + rate * reference ∧
  scale * reference ≤ scale * elapsed + rate * reference

-- a and b are the origin and driver limits in whole parts per billion.
def drift (a b : Nat) : Nat :=
  (scale * (a + b) + (scale - b - 1)) / (scale - b)

theorem rounded {a b q : Nat} (hb : b < scale) :
    drift a b ≤ q ↔ scale * (a + b) ≤ q * (scale - b) := by
  unfold drift
  rw [← Nat.lt_succ_iff, Nat.div_lt_iff_lt_mul (by omega), Nat.succ_mul]
  omega

-- The driver can be slow. Charge the full difference against its elapsed
-- time, even when both clocks err in opposite directions.
theorem relative {a b refTime origin driver : Nat} (hb : b < scale)
    (ho : Within refTime origin a) (hd : Within refTime driver b) :
    Within driver origin (drift a b) := by
  unfold Within at *
  have slow : (scale - b) * refTime ≤ scale * driver := by
    rw [Nat.sub_mul]
    omega
  have budget : (a + b) * refTime ≤ drift a b * driver := by
    apply Nat.le_of_mul_le_mul_left _ (by decide : 0 < scale)
    calc
      _ = scale * (a + b) * refTime := (Nat.mul_assoc ..).symm
      _ ≤ drift a b * (scale - b) * refTime :=
        Nat.mul_le_mul_right _ ((rounded hb).mp (Nat.le_refl (drift a b)))
      _ = drift a b * ((scale - b) * refTime) := Nat.mul_assoc ..
      _ ≤ drift a b * (scale * driver) := Nat.mul_le_mul_left _ slow
      _ = scale * (drift a b * driver) := Nat.mul_left_comm ..
  rw [Nat.add_mul] at budget
  omega

-- A fast origin and a slow driver attain the extreme over one second.
-- No smaller integer rate works for every interval satisfying the premises.
theorem sharp {a b q : Nat} (hb : b < scale) (hq : q < drift a b) :
    Within scale (scale + a) a ∧ Within scale (scale - b) b ∧
    ¬ Within (scale - b) (scale + a) q := by
  have fail : ¬ scale * (a + b) ≤ q * (scale - b) :=
    fun h => Nat.not_le_of_gt hq ((rounded hb).mpr h)
  have keep := Nat.mul_le_mul_left scale (Nat.le_of_lt hb)
  unfold Within
  rw [Nat.mul_add, Nat.mul_comm a scale, Nat.mul_sub, Nat.mul_comm b scale]
  rw [Nat.mul_add] at fail
  omega

example : drift 1 1 = 3 := by decide

end SplitClock
