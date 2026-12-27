import Std

namespace Compact

-- A size is the post-append decoded length. This is never a
-- speculative direct-read end. The direct path has space already.
def classOf (n : Nat) : Nat :=
  if n ≤ 16384 then 16384 else
  if n ≤ 32768 then 32768 else
  if n ≤ 65536 then 65536 else
  if n ≤ 131072 then 131072 else
  if n ≤ 258048 then 258048 else 4194304

def grow (f : Bool) (limit n c : Nat) : Nat :=
  if n ≤ c then c
  else if n ≤ 8192 then min (min (max (max (2*c) 8) n) 8192) (max 8 limit)
  else if f then limit
  else min (classOf n) limit

-- A fill_buf park does not call compact_upload at all. A direct
-- park can transiently clear the offered slots but cannot grow.
theorem direct (f : Bool) (limit n c x y : Nat)
    (valid : n ≤ c) (fits : x ≤ c - n) (read : y ≤ x) :
    grow f limit (n + x) c = c ∧ grow f limit (n + y) c = c := by
  unfold grow
  split <;> split <;> omega

theorem classBound (n : Nat) (lo : 8192 < n) (hi : n ≤ 258048) :
    n ≤ classOf n ∧ classOf n < 2 * n ∧ classOf n ≤ 258048 := by
  unfold classOf
  (repeat' split) <;> omega

-- The next accepted append uses its class even if it still fits.
-- In the latter case the previous class is already the same.
private theorem stable (m n : Nat) (old : m ≤ n) (fits : n ≤ classOf m) :
    classOf n = classOf m := by
  unfold classOf at *
  repeat' split at fits
  all_goals repeat' split
  all_goals omega

def shape (f : Bool) (limit n c : Nat) : Prop :=
  n ≤ limit ∧ n ≤ c ∧ c ≤ max 8 limit ∧
    (if n ≤ 8192 then c ≤ 8192
     else c = if f then limit else min (classOf n) limit)

inductive History (f : Bool) (limit : Nat) : Nat → Nat → Prop
  | empty : limit ≤ 4194304 → History f limit 0 0
  | commit : History f limit m c → m ≤ n → n ≤ limit →
      History f limit n (grow f limit n c)

theorem sound (h : History f limit n c) : limit ≤ 4194304 ∧ shape f limit n c := by
  induction h with
  | empty => unfold shape; simp; omega
  | @commit m c n _ old valid ih =>
    unfold shape at *
    have enough : n ≤ classOf n := by
      unfold classOf
      (repeat' split) <;> omega
    unfold grow
    split
    · rename_i fits
      by_cases small : n ≤ 8192
      · have : m ≤ 8192 := by omega
        simp [small, this] at *
        omega
      · have : ¬ m ≤ 8192 := by
          intro h
          simp [h] at ih
          omega
        simp [small, this] at *
        cases f
        · simp at *
          have same := stable m n old (by omega)
          omega
        · simp at *
          omega
    · split <;> (repeat' split) <;> omega

theorem fixed (h : History true limit n c) (big : 8192 < n) : c = limit := by
  have hs := (sound h).2
  simp [shape, Nat.not_le_of_gt big] at hs
  exact hs.2.2.2

-- The native probes use the default 4 MiB decoded bound.
theorem chunk (h : History false 4194304 n c) (big : 8192 < n) : c = classOf n := by
  have hs := (sound h).2
  have bound : classOf n ≤ 4194304 := by unfold classOf; (repeat' split) <;> omega
  simp [shape, Nat.not_le_of_gt big, Nat.min_eq_left bound] at hs
  omega

example : grow false 4194304 258047 131072 = 258048 := by decide
example : grow false 4194304 258049 258048 = 4194304 := by decide
example : grow true 4194304 8193 8192 = 4194304 := by decide

end Compact
