import Std

namespace Charged

-- n is the new accepted length. No append for an unfilled read.
def capacity (charge c n : Nat) : Nat :=
  if n ≤ c then c
  else if 258048 < n then charge
  else min (min (max (max (c * 2) 8) n) 258048) (max charge 8)

inductive History (charge : Nat) : Nat → Nat → Prop
  | empty : History charge 0 0
  | append : History charge m c → m ≤ n → n ≤ charge →
      History charge n (capacity charge c n)

-- Validated lengths, successful allocations at exactly the requested
-- capacity (minimum eight) and the same charge on each resume.
def bounded (charge n c : Nat) : Prop :=
  n ≤ charge ∧ n ≤ c ∧ c ≤ max charge 8 ∧
  (n ≤ 258048 → c ≤ 258048 ∧ c ≤ max (2*n - 1) 8) ∧
  (258048 < n → c = charge)

theorem bound (h : History charge n c) : bounded charge n c := by
  induction h with
  | empty => unfold bounded; omega
  | append _ old valid ih =>
    unfold bounded at *
    unfold capacity
    split
    · omega
    · split <;> omega

-- step_direct temporarily resizes up to x bytes, and truncates to
-- y received bytes (zero on park). Neither operation can grow.
theorem direct (h : History charge n c) (fits : x ≤ c - n)
    (read : y ≤ x) (remaining : x ≤ charge - n) :
    capacity charge c (n + x) = c ∧ History charge (n + y) c := by
  have b := bound h
  unfold bounded at b
  have fits' : ∀ z ≤ x, capacity charge c (n + z) = c := by
    intro z small
    unfold capacity
    split <;> omega
  refine ⟨fits' x (by omega), ?_⟩
  have next := History.append h (n := n + y) (by omega) (by omega)
  rwa [fits' y read] at next

-- Thus a non-buffer-width socket offer cannot be the first crossing.
theorem belowGate (h : History charge n c) (small : n ≤ 258048)
    (fits : x ≤ c - n) : n + x ≤ 258048 := by
  have b := bound h
  unfold bounded at b
  omega

-- One crossing and no further growth thereafter, even after parking.
theorem finalCapacity (h : History charge n c) (large : 258048 < n)
    (valid : next ≤ charge) : capacity charge c next = charge := by
  have eq := (bound h).2.2.2.2 large
  simp [capacity, eq, valid]

example : capacity 4194304 8192 8193 = 16384 := by decide
example : capacity 4194304 258048 258049 = 4194304 := by decide
example : capacity 16777216 258048 258049 = 16777216 := by decide

end Charged
