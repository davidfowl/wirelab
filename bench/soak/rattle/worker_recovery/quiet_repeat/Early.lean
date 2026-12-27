import Std

namespace Early

-- charge is stable through parking and resumption. Assume exact
-- successful reservations with the eight-byte minimum, an initially
-- empty vector and no other writers or size overflows.
def target (charge c n : Nat) : Nat :=
  if n ≤ c then c
  else if n > 524192 then charge
  else if charge > 258048 ∧ n > 16384 then
    min (if n ≤ 262144 then 262144 else 524192) charge
  else min (max (max (c * 2) 8) n) (if charge > 258048 then 16384 else max charge 8)

inductive History (charge : Nat) : Nat → Nat → Prop
  | empty : History charge 0 0
  | commit : History charge m c → m ≤ n → n ≤ charge →
      History charge n (target charge c n)

def bounded (charge n c : Nat) : Prop :=
  n ≤ charge ∧ n ≤ c ∧ c ≤ max charge 8 ∧
  (charge ≤ 258048 → c ≤ max 8 (2*n-1)) ∧
  (charge > 258048 → n ≤ 16384 → c ≤ 16384 ∧ c ≤ max 8 (2*n-1)) ∧
  (charge > 258048 → 16384 < n → n ≤ 262144 → c = min 262144 charge) ∧
  (262144 < n → n ≤ 524192 → c = min 524192 charge) ∧
  (524192 < n → c = charge)

theorem bound (h : History charge n c) : bounded charge n c := by
  induction h with
  | empty => unfold bounded; omega
  | commit _ old valid ih =>
    unfold bounded at *
    unfold target
    split
    · omega
    · split
      · omega
      · split
        · split <;> omega
        · split <;> omega

-- Preserve the benchmark's 16x and the library's 33x upper bounds.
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

-- Even if the full offer arrives, step_direct never needs more room.
theorem direct (h : History charge n c) (fits : x ≤ c - n)
    (read : y ≤ x) (remaining : x ≤ charge - n) :
    target charge c (n + x) = c ∧ History charge (n + y) c := by
  have b := bound h
  unfold bounded at b
  have keep : ∀ z ≤ x, target charge c (n + z) = c := by
    intro z small
    unfold target
    split <;> omega
  refine ⟨keep x (by omega), ?_⟩
  have next := History.commit h (n := n + y) (by omega) (by omega)
  rwa [keep y read] at next

theorem offers (h : History charge n c) (large : charge > 258048)
    (fits : x ≤ c - n) :
    (n ≤ 16384 → n + x ≤ 16384) ∧ (n ≤ 262144 → n + x ≤ 262144) ∧
    (n ≤ 524192 → n + x ≤ 524192) := by
  have b := bound h
  unfold bounded at b
  omega

-- One unit of logical mapping room suffices through the second stage
-- if the allocator's header and alignment consume at most 96 bytes.
theorem room (h : History charge n c) (prior : n ≤ 524192)
    (overhead : pad ≤ 96) : c + pad ≤ 524288 := by
  have b := bound h
  unfold bounded at b
  omega

example : target 258048 16384 16385 = 32768 := by decide
example : target 258049 16384 16385 = 258049 := by decide
example : target 4194304 16384 16385 = 262144 := by decide
example : target 4194304 262144 262145 = 524192 := by decide
example : target 4194304 524192 524193 = 4194304 := by decide
-- Moving directly to the original first stage here would break 16x.
example : 16 * 16385 < 524192 := by decide

end Early
