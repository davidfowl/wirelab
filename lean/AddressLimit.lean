namespace AddressLimit

-- Keys have already been normalized by the host. A live list is independent
-- of the implementation's counters. Order is immaterial to the bound.
abbrev Counts := Nat → Nat

def add (c : Counts) (key : Nat) : Counts :=
  fun k => if k = key then c k + 1 else c k

def dropCharge (c : Counts) (key : Nat) : Counts :=
  fun k => if k = key then c k - 1 else c k

-- Positive, enabled limit. Each successful admission owns one entry through
-- teardown. A release may consume any live occurrence. Refusal has no effect.
inductive Reachable (limit : Nat) : Counts → List Nat → Prop where
  | empty : Reachable limit (fun _ => 0) []
  | admit {c live key} : Reachable limit c live → c key < limit →
      Reachable limit (add c key) (key :: live)
  | close {c left key right} : Reachable limit c (left ++ key :: right) →
      Reachable limit (dropCharge c key) (left ++ right)

theorem exact {limit c live} (h : Reachable limit c live) (k : Nat) :
    c k = live.count k ∧ c k ≤ limit := by
  induction h with
  | empty => simp
  | @admit c live key _ room ih =>
    by_cases same : k = key
    · subst key
      simp [add, List.count_cons, ih.1]
      omega
    · simpa [add, same, Ne.symm same, List.count_cons] using ih
  | @close c left key right _ ih =>
    by_cases same : k = key
    · subst key
      simp [List.count_append, List.count_cons] at ih
      simp [dropCharge, List.count_append]
      omega
    · simpa [dropCharge, same, Ne.symm same, List.count_append, List.count_cons] using ih

theorem independent (c : Counts) (a b : Nat) (different : b ≠ a) :
    add c a b = c b ∧ dropCharge c a b = c b := by
  simp [add, dropCharge, different]

theorem restored {limit c left key right}
    (h : Reachable limit c (left ++ key :: right)) :
    dropCharge c key key < limit := by
  have own := exact h key
  simp [List.count_append, List.count_cons] at own
  simp [dropCharge]
  omega

#print axioms exact
#print axioms independent
#print axioms restored
end AddressLimit
