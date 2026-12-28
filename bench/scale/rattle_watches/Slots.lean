import Std

-- At stable boundaries one unused slot belongs to a room with space.
theorem sibling (a b x y : Nat) (full : x = a)
    (spare : x + y < a + b) : y < b := by omega

-- No aggregate increase in request workers, connections or pending output.
theorem partition (n cap : Nat)
    (rooms : n = 1 ∨ n = 2 ∨ n = 4 ∨ n = 8) (size : cap = 512 ∨ cap = 1024) :
    n * (8 / n) = 8 ∧ n * (cap / n) = cap ∧
    n * (134217728 / n) = 134217728 := by
  rcases rooms with h|h|h|h <;> rcases size with s|s <;> subst n cap <;> decide

-- A common clock is needed to compare these stamps. The route picks
-- another room only for a strictly smaller minimum. Missing candidates
-- carry the sentinel u64::MAX until the final eligibility check.
def choose (localStamp sibling : Nat) : Nat :=
  if sibling < localStamp then sibling else localStamp

theorem oldest (here there : Nat) (locals siblings : List Nat)
    (a : ∀ x ∈ locals, here ≤ x)
    (b : ∀ x ∈ siblings, there ≤ x) :
    ∀ x ∈ locals ++ siblings, choose here there ≤ x := by
  intro x inUnion
  rw [List.mem_append] at inUnion
  unfold choose
  rcases inUnion with hl|hr
  · specialize a x hl
    split <;> omega
  · specialize b x hr
    split <;> omega
