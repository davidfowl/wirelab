import Std

-- The target is additional to ordinary Vec growth. Zero means skip the
-- explicit reservation. A fixed length is the already admitted charge.
def target (fixed : Bool) (total used : Nat) : Nat :=
  if fixed = true ∧ total ≥ 327680 ∧ total ≤ 4194304 ∧ used ≥ 20480 then
    if used >= 262144 then total else 327680
  else 0

theorem chunked (n used : Nat) : target false n used = 0 := by
  simp [target]

theorem small (n used : Nat) (h : n < 327680 ∨ used < 20480) :
    target true n used = 0 := by
  simp [target]
  split <;> omega

-- The current input is real content and cannot exceed the declared length.
-- This bounds each explicit target. It says nothing about allocator rounding.
theorem bounded (n used : Nat) (h : used ≤ n) :
    let t := target true n used
    t = 0 ∨ (used ≤ t ∧ t ≤ n ∧ t ≤ 16 * used) := by
  dsimp only [target]
  split
  · split <;> omega
  · omega

-- A maximum offer cannot grow the vector past the stage before the
-- collector can make its final reservation.
theorem crosses (used offer : Nat) (h : used < 262144) (w : offer ≤ 65536) :
    used + offer ≤ 327680 := by omega

-- Only two positive targets exist for a fixed charge. A successful
-- explicit reservation leaves at least its target as capacity. If
-- capacity never shrinks, three increasing targets are impossible.
theorem at_most_two (n x y z : Nat)
    (first : 0 < target true n x)
    (second : target true n x < target true n y)
    (third : target true n y < target true n z) : False := by
  have shape (k : Nat) : target true n k = 0 ∨ target true n k = 327680 ∨ target true n k = n := by
    unfold target
    split
    · split <;> omega
    · omega
  have a := shape x
  have b := shape y
  have c := shape z
  omega
