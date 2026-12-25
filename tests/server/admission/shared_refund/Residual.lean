import BodyBudget

namespace Residual
open BodyBudget BodyBudget.Lifetime StreamLength

-- The task and the write share ONE charge. Other hosts have their own
-- charges. Cleanup observes the end of transport use. Settle observes the
-- original task. The counter snapshot begins with all charges present.
def remaining (free charge : Nat) (events : List Event) : Nat :=
  free + (Lifetime.run events).2 * charge

theorem available {events active running}
    (h : History events active running) (free charge : Nat) :
    remaining free charge events =
      if active || running then free else free + charge := by
  unfold remaining
  rw [refunds h]
  split <;> simp

-- The contender may use the residual only. This does not assume an
-- atomic read by an external observer or that a refund runs promptly.
theorem admission {events active running} {debit : Debit}
    (h : History events active running) (d : Refines debit)
    {capacity free charge : Nat} {others : List Nat}
    (r : Reachable debit capacity free (charge :: others)) (ask : Nat) :
    (debit (remaining free charge events) ask).isSome = true ↔
      others.sum + (if active || running then charge else 0) + ask ≤ capacity := by
  have sum := conserved d r
  simp only [List.sum_cons] at sum
  rw [available h, d]
  cases active <;> cases running <;> simp <;> omega

-- With no intervening reservation, two Expect outcomes determine the
-- exact free balance even if a reported free counter is untrustworthy.
theorem exactResidual {debit : Debit} (d : Refines debit)
    (free charge observed : Nat) (events : List Event) :
    let left := remaining free charge events
    (debit left (observed + 1) = none ∧ (debit left observed).isSome = true) ↔
      left = observed :=
  (probes d _ _).1

-- Finishing either owner alone cannot admit a two-byte contender here.
example : remaining 1 3 [.cleanup, .start] = 1 ∧
          remaining 1 3 [.settle, .start] = 1 ∧
          remaining 1 3 [.cleanup, .settle, .start] = 4 ∧
          remaining 1 3 [.settle, .cleanup, .start] = 4 := by decide

#print axioms admission
#print axioms exactResidual
end Residual
