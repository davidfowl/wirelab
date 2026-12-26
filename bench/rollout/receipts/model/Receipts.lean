import Std

namespace PostReceipts

-- #272. Use all process reports from the run. Ignore event order but
-- preserve multiplicity, so two receipts for one ID cannot count as one.
def missing (xs ys : List Nat) : List Nat :=
  xs.filter fun id => !ys.contains id

def Checked (attempts receipts replies : List Nat) : Prop :=
  ∀ id, replies.count id ≤ receipts.count id ∧
        receipts.count id ≤ attempts.count id ∧ attempts.count id ≤ 1

private theorem difference {xs ys : List Nat} (id : Nat)
    (included : ys.count id ≤ xs.count id) (unique : xs.count id ≤ 1) :
    (missing xs ys).count id + ys.count id = xs.count id := by
  by_cases h : id ∈ ys
  · have none : (missing xs ys).count id = 0 := by
      apply List.count_eq_zero.mpr
      simp [missing, h]
    have pos := List.count_pos_iff.mpr h
    omega
  · have keep : (missing xs ys).count id = xs.count id :=
      List.count_filter (by simp [h])
    rw [keep, List.count_eq_zero.mpr h, Nat.add_zero]

-- An unanswered attempt belongs to exactly one of two lists. Permutation
-- allows different orders of arrival at the server and at the client.
theorem unanswered {attempts receipts replies : List Nat}
    (ok : Checked attempts receipts replies) :
    (missing attempts replies).Perm
      (missing receipts replies ++ missing attempts receipts) := by
  apply List.perm_iff_count.mpr
  intro id
  obtain ⟨hr, ha, hu⟩ := ok id
  have := difference id (Nat.le_trans hr ha) hu
  have applied := difference id hr (Nat.le_trans ha hu)
  have absent := difference id ha hu
  rw [List.count_append]
  omega

-- Only after checking individual IDs can totals discharge this obligation.
theorem equalTotals {attempts receipts replies : List Nat}
    (ok : Checked attempts receipts replies) (same : receipts.length = replies.length) :
    missing receipts replies = [] := by
  have split : (missing receipts replies ++ replies).Perm receipts := by
    apply List.perm_iff_count.mpr
    intro id
    obtain ⟨hr, ha, hu⟩ := ok id
    rw [List.count_append]
    exact difference id hr (Nat.le_trans ha hu)
  have sizes := split.length_eq
  rw [List.length_append] at sizes
  apply List.length_eq_zero_iff.mp
  omega

-- Totals alone let a reply to 12 conceal the absent reply to 11.
theorem wrongId : ([11] : List Nat).length = [12].length ∧
    missing [11] [12] = [11] ∧ missing [12] [11] = [12] ∧
    ¬ Checked [11, 12] [11] [12] := by
  refine ⟨by decide, by decide, by decide, fun h => ?_⟩
  have impossible := (h 12).1
  contradiction

-- Membership alone also loses multiplicity when two processes report 11.
example : ¬ Checked [11] ([11] ++ [11]) [11] := by
  intro h
  have impossible := (h 11).2.1
  contradiction

-- Even knowing the total number of recorded effects cannot tell a client
-- which unanswered POST ran. Both reports satisfy the per-ID checks.
theorem ambiguous : Checked [11, 12] [11] [] ∧ Checked [11, 12] [12] [] ∧
    missing [11] [] ≠ missing [12] [] := by
  refine ⟨?_, ?_, by decide⟩ <;> intro id <;>
    by_cases a : id = 11 <;> by_cases b : id = 12 <;>
    simp_all [List.count_cons, eq_comm] <;> omega

#print axioms unanswered
#print axioms equalTotals
#print axioms wrongId
#print axioms ambiguous

end PostReceipts
