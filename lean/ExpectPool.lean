import BloodGrant

namespace ExpectPool

-- Successful parsing is a premise. No assumptions on statuses after the final.
theorem witness (xs rest : List Nat) (s i : Nat)
    (hints : ∀ x ∈ xs, 102 ≤ x ∧ x < 200) (last : 200 ≤ s) :
    GrantBridge.Trace false i (xs ++ s :: rest) 0 := by
  induction xs generalizing i with
  | nil =>
    apply GrantBridge.Trace.stop (by omega)
    rw [GrantBridge.agreement _ _ _ _ (by omega),BudgetGateIL.rule]
    by_cases h : i < Expect.limit
    · rw [if_pos h, GateIL.lookup]
      simp [Expect.classify,show s ≠ 100 by omega, Nat.not_lt.mpr last]
      <;> rfl
    · rw [if_neg h]
  | cons x xs ih =>
    obtain ⟨lo,hi⟩ := hints x (by simp)
    rw [List.cons_append]
    by_cases h : i < Expect.limit
    · apply GrantBridge.Trace.wait (by omega) _ (ih (i+1) (fun y hy => hints y (by simp [hy])))
      rw [GrantBridge.agreement _ _ _ _ (by omega),BudgetGateIL.rule,if_pos h,GateIL.lookup]
      simp only [Expect.classify,if_neg (show x ≠ 100 by omega), if_pos (And.intro lo hi)]
      rfl
    · apply GrantBridge.Trace.stop (by omega)
      rw [GrantBridge.agreement _ _ _ _ (by omega),BudgetGateIL.rule,if_neg h]

theorem noRelease (xs rest : List Nat) (s i : Nat)
    (hints : ∀ x ∈ xs, 102 ≤ x ∧ x < 200) (last : 200 ≤ s) :
    BudgetGateIL.run false i (xs ++ s :: rest) = some 0 :=
  GrantBridge.driver (witness xs rest s i hints last)

theorem across (xs rest : List Nat) (s : Nat)
    (hints : ∀ x ∈ xs, 102 ≤ x ∧ x < 200) (last : 200 ≤ s) :
    BloodGrant.run false 0 (xs ++ s :: rest) = some 0 ∧
    ∀ n, GrantBridge.Trace false 0 (xs ++ s :: rest) n → n = 0 := by
  have h := noRelease xs rest s 0 hints last
  constructor
  · rw [BloodGrant.driver]; exact h
  · intro n t
    exact Option.some.inj ((GrantBridge.driver t).symm.trans h)

def reusable (size taken : Nat) (close : Bool) : Prop :=
  taken = size ∧ close = false

theorem front (size received : Nat) (close : Bool) (pending : received < size) :
    ¬ reusable size received close := fun h => (Nat.ne_of_lt pending) h.1

theorem back (size received forwarded consumed : Nat)
    (full : received = size)
    (order : consumed ≤ forwarded ∧ forwarded ≤ received)
    (queued : 0 < (received - forwarded) + (forwarded - consumed)) :
    reusable size received false ∧ ¬ reusable size consumed false :=
  ⟨⟨full,rfl⟩,front _ _ _ (by omega)⟩

-- Removing a final changes the result. Rejecting every trace fails the second check.
theorem skipFinal :
    BudgetGateIL.run false 0 [103,200,100] = some 0 ∧
    BudgetGateIL.run false 0 [103,100] = some 1 := by decide

#print axioms skipFinal
#print axioms witness
#print axioms noRelease
#print axioms across
#print axioms front
#print axioms back
end ExpectPool
