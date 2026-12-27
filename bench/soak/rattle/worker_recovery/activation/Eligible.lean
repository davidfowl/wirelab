import Std

namespace Eligible

-- busy counts the registered workers between Book and Return.
def count (work : Nat → Bool) (n : Nat) : Nat := (List.range n).countP work

theorem monotone (work : Nat → Bool) (a b : Nat) (h : a ≤ b) :
    count work a ≤ count work b := by
  induction b with
  | zero => have : a = 0 := by omega
            subst a
            exact Nat.le_refl _
  | succ k ih =>
    by_cases e : a = k + 1
    · subst a
      exact Nat.le_refl _
    · specialize ih (by omega)
      unfold count at *
      rw [List.range_succ, List.countP_append]
      omega

theorem partition (work : Nat → Bool) (n : Nat) :
    count work n + count (fun i => !work i) n = n := by
  induction n with
  | zero => rfl
  | succ n ih =>
    unfold count at *
    rw [List.range_succ, List.countP_append, List.countP_append]
    cases h : work n <;> simp [h] <;> omega

-- A non-busy worker in this prefix cannot remain asleep at the gate.
-- Its next step can still depend on scheduling and event readiness.
theorem enough (work : Nat → Bool) (n busy : Nat) (ledger : count work n = busy) :
    min 2 (n - busy) ≤ count (fun i => !work i) (min n (busy + 2)) := by
  have := monotone work (min n (busy + 2)) n (by omega)
  have := partition work (min n (busy + 2))
  omega

theorem newlyEligible (index busy : Nat) :
    (index ≥ busy + 2 ∧ index < (busy + 1) + 2) ↔ index = (busy + 1) + 1 := by
  omega

#print axioms enough
#print axioms newlyEligible
end Eligible
