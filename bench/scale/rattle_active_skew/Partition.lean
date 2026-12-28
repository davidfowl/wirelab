import Std

-- All other rooms fit at most (k-1) times their local ceiling.
-- The count is for the complete, registered 1,000-peer snapshot.
theorem canSelect (k localCount others : Nat)
    (width : k = 2 ∨ k = 4 ∨ k = 8)
    (total : localCount + others = 1000)
    (bound : others ≤ (k - 1) * (1024 / k)) :
    localCount ≥ 104 := by
  rcases width with h|h|h <;> subst k <;> simp at bound <;> omega

theorem fixedPools (k : Nat) (width : k = 2 ∨ k = 4 ∨ k = 8) :
    k * (8 / k) = 8 ∧ k * (1024 / k) = 1024 ∧
    (100 / k) * k + 100 % k = 100 ∧ (100 / k) + 1 ≤ 104 := by
  rcases width with h|h|h <;> subst k <;> decide

-- The client order has no repeats in a full pass.
theorem stride (i j : Nat) (a : i < 1000) (b : j < 1000)
    (equal : (317 * i + 73) % 1000 = (317 * j + 73) % 1000) :
    i = j := by
  have inverse (x : Nat) (small : x < 1000) :
      (653 * ((317 * x + 73) % 1000) + 331) % 1000 = x := by
    rw [Nat.add_mod, Nat.mul_mod, Nat.mod_mod]
    omega
  rw [← inverse i a, equal, inverse j b]
