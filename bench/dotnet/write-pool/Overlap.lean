import Std

namespace WritePool

-- One write category. Among the s suspended calls, m migrated and r
-- reused a backing object. The j calls counted by both occupy one cell.
def Table (s m r j : Nat) : Prop :=
  ∃ both migratedOnly reusedOnly neither : Nat,
    both + migratedOnly + reusedOnly + neither = s ∧
    both + migratedOnly = m ∧ both + reusedOnly = r ∧ both = j

theorem checked (s m r j : Nat) (a : j ≤ m) (b : j ≤ r) (c : m + r ≤ s + j) :
    Table s m r j := by
  exact ⟨j, m - j, r - j, s + j - (m + r), by omega⟩

theorem feasible (s m r j : Nat) :
    Table s m r j ↔ j ≤ m ∧ j ≤ r ∧ m + r ≤ s + j := by
  constructor
  · rintro ⟨both, migratedOnly, reusedOnly, neither, total, migrated, reused, joint⟩
    omega
  · rintro ⟨a, b, c⟩
    exact checked s m r j a b c

-- Both margins fit separately. The claimed overlap leaves no room
-- for their union, even though it respects both upper bounds.
example : 0 ≤ 1 ∧ 1 ≤ 1 ∧ ¬ Table 1 1 1 0 := by
  rw [feasible]
  decide

example : 2 ≤ 7 ∧ 2 ≤ 6 ∧ 7 ≤ 10 ∧ 6 ≤ 10 ∧ ¬ Table 10 7 6 2 := by
  rw [feasible]
  decide

example : Table 10 7 6 3 := checked 10 7 6 3 (by decide) (by decide) (by decide)

#print axioms checked
#print axioms feasible
end WritePool
