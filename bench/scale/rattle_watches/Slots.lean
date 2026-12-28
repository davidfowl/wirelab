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
