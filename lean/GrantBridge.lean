import GrantSpec
import BudgetGateIL

namespace GrantBridge
open Expect
set_option maxHeartbeats 1500000

-- The contract describes a unique result for parsed statuses. Restrict
-- instantiations to values representable on both machines.
theorem agreement (sent : Bool) (status seen result : Nat) (h : 100 ≤ status) :
    grantSpec sent status seen result ↔
      BudgetGateIL.execute sent status seen = some result := by
  rw [BudgetGateIL.rule, GateIL.lookup]
  unfold classify limit grantSpec
  cases sent <;> (repeat' split) <;> simp [code,decideStep] <;> omega

-- Relational semantics for any finite trace satisfying the extracted
-- clauses. No implementation or compiler assumption is an axiom here.
inductive Trace : Bool → Nat → List Nat → Nat → Prop where
  | nil : Trace sent i [] 0
  | wait : 100 ≤ s → grantSpec sent s i 0 →
      Trace sent (i+1) xs n → Trace sent i (s::xs) n
  | send : 100 ≤ s → grantSpec sent s i 1 →
      Trace true (i+1) xs n → Trace sent i (s::xs) (1+n)
  | stop : 100 ≤ s → grantSpec sent s i 2 → Trace sent i (s::xs) 0

theorem driver (t : Trace sent i xs n) : BudgetGateIL.run sent i xs = some n := by
  induction t with
  | nil => rfl
  | wait hs h _ ih => rw [BudgetGateIL.run,(agreement _ _ _ _ hs).mp h]; exact ih
  | send hs h _ ih => rw [BudgetGateIL.run,(agreement _ _ _ _ hs).mp h]; simp [ih]
  | stop hs h => rw [BudgetGateIL.run,(agreement _ _ _ _ hs).mp h]

theorem release (t : Trace false 0 xs n) :
    n ≤ 1 ∧ (n = 1 ↔ permitted ((xs.take 16).map classify)) := by
  obtain ⟨m,hm,bound⟩ := BudgetGateIL.onceOnly xs
  rw [driver t,Option.some.injEq] at hm
  rw [← BudgetGateIL.exactly,driver t,Option.some.injEq]
  exact ⟨hm.symm ▸ bound,Iff.rfl⟩

#print axioms agreement
#print axioms driver
#print axioms release
end GrantBridge
