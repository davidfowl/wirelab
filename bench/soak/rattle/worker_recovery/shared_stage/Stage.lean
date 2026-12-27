import Std

namespace Stage

-- Unchanged sizes use the existing vector. A buffered append can
-- request more only after the parser supplies the decoded slice.
def capacity (charge c n : Nat) : Nat :=
  if n ≤ c then c
  else if n > 524192 then charge
  else if charge > 258048 ∧ n > 32768 then min 524192 charge
  else min (max (max (c * 2) 8) n) (if charge > 258048 then 32768 else max charge 8)

inductive History (charge : Nat) : Nat → Nat → Prop
  | empty : History charge 0 0
  | commit : History charge m c → m ≤ n → n ≤ charge →
      History charge n (capacity charge c n)

-- Assume stable charge across visits and exact capacities with
-- eight as the minimum allocation. No arithmetic overflow.
def bounded (charge n c : Nat) : Prop :=
  n ≤ charge ∧ n ≤ c ∧ c ≤ max charge 8 ∧
  (charge ≤ 258048 → c ≤ max 8 (2*n-1)) ∧
  (charge > 258048 → n ≤ 32768 → c ≤ 32768 ∧ c ≤ max 8 (2*n-1)) ∧
  (charge > 258048 → 32768 < n → n ≤ 524192 → c = min 524192 charge) ∧
  (524192 < n → c = charge)

theorem bound (h : History charge n c) : bounded charge n c := by
  induction h with
  | empty => unfold bounded; omega
  | commit _ old valid ih =>
    unfold bounded at *
    unfold capacity
    split
    · omega
    · split
      · omega
      · split
        · omega
        · split <;> omega

theorem benchmark (h : History charge n c) (limit : charge ≤ 4194304) :
    c ≤ max 8 (16*n) := by
  have b := bound h
  unfold bounded at b
  omega

theorem library (h : History charge n c) (limit : charge ≤ 16777216) :
    c ≤ max 8 (33*n) := by
  have b := bound h
  unfold bounded at b
  omega

-- No speculative growth through step_direct. Even a park is y = 0.
theorem direct (h : History charge n c) (fits : x ≤ c - n)
    (read : y ≤ x) (remaining : x ≤ charge - n) :
    capacity charge c (n + x) = c ∧ History charge (n + y) c := by
  have b := bound h
  unfold bounded at b
  have keep : ∀ z ≤ x, capacity charge c (n + z) = c := by
    intro z small
    unfold capacity
    split <;> omega
  refine ⟨keep x (by omega), ?_⟩
  have next := History.commit h (n := n + y) (by omega) (by omega)
  rwa [keep y read] at next

-- A direct offer cannot be the first crossing of either boundary.
theorem offers (h : History charge n c) (large : charge > 258048)
    (fits : x ≤ c - n) :
    (n ≤ 32768 → n + x ≤ 32768) ∧ (n ≤ 524192 → n + x ≤ 524192) := by
  have b := bound h
  unfold bounded at b
  omega

example : capacity 258048 32768 32769 = 65536 := by decide
example : capacity 258049 32768 32769 = 258049 := by decide
example : capacity 4194304 32768 32769 + 64 + 32 = 524288 := by decide
example : capacity 4194304 524192 524193 = 4194304 := by decide
example : 32 * 524193 < capacity 16777216 524192 524193 := by decide

end Stage
