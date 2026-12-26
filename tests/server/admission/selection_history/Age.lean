import Std

namespace SelectionHistory

-- Server observations at selection. The caller joins these to a
-- verified follow-up and an EOF from a single listener launch.
structure Sample where
  poll : Nat
  scan : Nat
  stamp : Nat
  number : Nat

def inputs (s : Sample) : Nat × Nat × Nat × Nat :=
  (s.poll, s.scan, s.scan - s.stamp, s.number)

-- Even a rule using all four inputs would have to assign two results
-- to the same argument. Socket state and later reads are outside it.
def Conflict (lost verified : Sample) : Prop :=
  100 ≤ lost.scan - lost.stamp ∧ 100 ≤ verified.scan - verified.stamp ∧
  ¬ ∃ predict : Nat × Nat × Nat × Nat → Bool,
    predict (inputs lost) = false ∧ predict (inputs verified) = true

theorem opposite (lost verified : Sample)
    (oldEnough : lost.stamp + 100 ≤ lost.scan ∧ verified.stamp + 100 ≤ verified.scan)
    (same : inputs lost = inputs verified) : Conflict lost verified := by
  unfold Conflict
  refine ⟨by omega, by omega, ?_⟩
  rintro ⟨predict, no, yes⟩
  rw [same, yes] at no
  contradiction

#print axioms opposite
end SelectionHistory
