import Std

namespace LastGrowth

/- A known fixed length L, an initially empty byte vector and successful
reservations. Assume the stated doubling policy and that reserve_exact
reports exactly L slots. Every append path uses this policy. A short read
or park keeps capacity but advances length by only the bytes accepted.
Natural-number arithmetic omits machine overflow, allocator costs, and
physical memory consumption. This does not establish eventual progress. -/

def ordinary (n c x : Nat) : Nat :=
  if c - n < x then max 8 (max (2 * c) (n + x)) else c

-- Return the next capacity and the number of exact reservations this step.
def step (L n c x : Nat) : Nat × Nat :=
  if c - n < x ∧ L / 2 < c then (L, 1) else (ordinary n c x, 0)

-- Compare the same offer from the same state, not two diverging runs.
theorem noLarger (L n c x : Nat) :
    (step L n c x).1 ≤ ordinary n c x := by
  unfold step ordinary
  split
  · split <;> simp only <;> omega
  · exact Nat.le_refl _

-- Indices track committed length, retained capacity and exact reservations.
inductive History (L : Nat) : Nat → Nat → Nat → Prop where
  | start : History L 0 0 0
  | read : History L n c k → x ≤ L - n → y ≤ x →
      History L (n + y) (step L n c x).1 (k + (step L n c x).2)

theorem invariant (h : History L n c k) :
    n ≤ L ∧ n ≤ c ∧ c ≤ max 8 L ∧ k ≤ 1 ∧ (k = 1 → c = L) := by
  induction h with
  | start => omega
  | @read n c k x y _ bound taken ih =>
    have hL : L ≤ max 8 L := Nat.le_max_right _ _
    unfold step ordinary
    split
    · simp [hL]
      omega
    · split <;> simp only <;> omega

theorem complete (h : History L L c k) (large : 8 ≤ L) : c = L := by
  have := invariant h
  omega

-- A fixed request split into these two buffered steps can exceed the
-- declared size even though the direct reader is never eligible.
example : ordinary 0 0 4097 = 4097 ∧
    ordinary 4097 4097 4096 = 8194 ∧
    step 8193 4097 4097 4096 = (8193, 1) := by decide

-- A large offer can grow the vector before any bytes arrive. A park
-- then changes only the next offer. The following read needs no reserve.
example : step 4194304 3932160 3932160 65536 = (4194304, 1) ∧
    step 4194304 3932160 4194304 8192 = (4194304, 0) := by decide

end LastGrowth
