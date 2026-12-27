import Std

namespace Spare

/- Counts are natural numbers. A read supplies a prefix of at most the
offered size. These are bounds on the requested space, not on allocator
behavior, transport progress, or the result of an EOF decision. -/

def choice (requested spare : Nat) : Nat :=
  if 8192 ≤ spare then min requested spare else requested

def offer (requested spare left : Nat) : Nat :=
  min (choice requested spare) left

-- The threshold is inclusive. Always taking the spare space would
-- give a zero-length offer when the existing vector is full.
example : offer 65536 0 65536 = 65536 := by decide
example : offer 65536 8191 65536 = 65536 := by decide
example : offer 65536 8192 65536 = 8192 := by decide
example : offer 65536 32768 65536 = 32768 := by decide

variable {len capacity requested left n : Nat}

theorem bounds (lo : 8192 ≤ requested) (hi : requested ≤ 65536)
    (enough : 8192 ≤ left) :
    8192 ≤ offer requested (capacity - len) left ∧
    offer requested (capacity - len) left ≤ min requested left ∧
    min requested left ≤ 65536 := by
  unfold offer choice
  split <;> omega

theorem fits (room : 8192 ≤ capacity - len) :
    len + choice requested (capacity - len) ≤ capacity ∧
    len + offer requested (capacity - len) left ≤ capacity := by
  unfold offer choice
  rw [if_pos room]
  omega

-- A smaller offer is exactly the case where the baseline would need
-- growth and the new offer instead fills a usable remainder.
theorem comparison (valid : len ≤ capacity) :
    offer requested (capacity - len) left =
      if 8192 ≤ capacity - len ∧ capacity < len + min requested left
      then capacity - len else min requested left := by
  unfold offer choice
  split <;> split <;> omega

-- Only the returned count advances the cursor. This includes zero.
theorem advance (read : n ≤ offer requested (capacity - len) left) :
    len + n + (left - n) = len + left ∧
    (8192 ≤ capacity - len → len + n ≤ capacity) := by
  unfold offer choice at read
  split at read <;> omega

theorem prefixConserved (done pending : List UInt8)
    (read : n ≤ offer requested (capacity - done.length) pending.length) :
    (done ++ pending.take n).length = done.length + n ∧
    (done ++ pending.take n) ++ pending.drop n = done ++ pending := by
  have h : n ≤ pending.length := Nat.le_trans read (Nat.min_le_right _ _)
  simp [List.append_assoc, Nat.min_eq_left h]

-- Fixed 4 MiB example. Model the pinned byte vector's growth rule.
-- The first 8 KiB are already present. Suppose the next three offers
-- fill completely without parking. No such assumption on later calls.
def resize (cap required : Nat) : Nat :=
  if required ≤ cap then cap else max required (2 * cap)

example :
    let a := resize 8192 (8192 + offer 16384 0 4186112)
    let b := resize a (24576 + offer 32768 (a - 24576) 4169728)
    let c := resize b (57344 + offer 65536 (b - 57344) 4136960)
    (a, b, c) = (24576, 57344, 122880) := by decide

inductive Finish : Nat → Nat → Nat → Prop where
  | done {cap} : Finish 4194304 cap cap
  | step {size cap offered used final} :
      offered ≤ 65536 → size + offered ≤ 4194304 → used ≤ offered →
      Finish (size + used) (resize cap (size + offered)) final →
      Finish size cap final

private def reachable (c : Nat) : Prop :=
  c = 122880 ∨ c = 245760 ∨ c = 491520 ∨ c = 983040 ∨
  c = 1966080 ∨ c = 3932160 ∨ c = 7864320

-- Once the capacity is at least 64 KiB, an offer can at most double it.
-- The last doubling happens even if some reads returned zero bytes.
private theorem finalSlots {size cap final : Nat}
    (run : Finish size cap final) (fitsNow : size ≤ cap)
    (chain : reachable cap) : final = 7864320 := by
  induction run with
  | done =>
    unfold reachable at chain
    omega
  | step bound within returned _ ih =>
    apply ih
    · unfold resize
      split <;> omega
    · unfold reachable at chain ⊢
      unfold resize
      split <;> omega

theorem fixedCapacity {final : Nat}
    (run : Finish 122880 122880 final) : final = 7864320 :=
  finalSlots run (by decide) (Or.inl rfl)

end Spare
