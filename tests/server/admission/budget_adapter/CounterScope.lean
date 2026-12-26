import BodyBudget

namespace CounterScope

open StreamLength

-- Ports 1–4 of the shared body_budget.py adapter. The streaming and
-- intentionally private listeners do not belong to this population.
inductive Port where
  | stopping | listener | hostA | hostB

open Port

-- Each endpoint always charges the counter named by its key. Start
-- every pair with four free bytes per key and no other live charges.
-- A has a fixed two-byte grant. B tries three bytes, then two, while
-- the first grant is still outstanding. Refusal leaves the balance intact.
def pair (debit : Debit) (key : Port → Nat) (a b : Port) : Prop :=
  let free := if key a = key b then 4 - 2 else 4
  debit free 3 = none ∧ (debit free 2).isSome = true

theorem detects (debit : Debit) (h : Refines debit) (key : Port → Nat) (a b : Port) :
    pair debit key a b ↔ key a = key b := by
  unfold pair
  dsimp only
  rw [(BodyBudget.probes h _ 2).1]
  split <;> simp_all

theorem connected (debit : Debit) (h : Refines debit) (key : Port → Nat) :
    (pair debit key stopping listener ∧ pair debit key hostA hostB ∧
     pair debit key listener hostA) ↔ ∀ a b, key a = key b := by
  simp only [detects debit h]
  constructor
  · rintro ⟨ab, cd, bc⟩ a b
    cases a <;> cases b <;> simp [ab, bc, cd]
  · intro same
    exact ⟨same _ _, same _ _, same _ _⟩

def splitGroups : Port → Nat
  | stopping | listener => 0
  | hostA | hostB => 1

-- A listener-only run and a host-only run can both pass on two budgets.
theorem mixedNeeded (debit : Debit) (h : Refines debit) :
    pair debit splitGroups stopping listener ∧ pair debit splitGroups hostA hostB ∧
    ¬ pair debit splitGroups listener hostA := by
  simp [detects debit h, splitGroups]

#print axioms detects
#print axioms connected
#print axioms mixedNeeded
end CounterScope
