import GrantPhases
namespace UploadHistory
open GrantBridge

-- The existing forward proof is conditional on a Rattle trace. Build
-- that trace from the decisions for any list of parsed statuses.
theorem reconstruct (xs : List Nat) (valid : ∀ x ∈ xs, 100 ≤ x)
    (run : BudgetGateIL.run sent i xs = some n) : Trace sent i xs n := by
  induction xs generalizing sent i n with
  | nil =>
    simp [BudgetGateIL.run] at run
    subst n
    exact .nil
  | cons s xs ih =>
    have hs := valid s (by simp)
    have tail : ∀ x ∈ xs, 100 ≤ x := by
      intro x hx
      exact valid x (by simp [hx])
    rw [BudgetGateIL.run] at run
    split at run
    · exact .wait hs ((agreement _ _ _ _ hs).mpr (by assumption)) (ih tail run)
    · rename_i h
      cases next : BudgetGateIL.run true (i+1) xs with
      | none => simp [next] at run
      | some k =>
        simp [next] at run
        subst n
        exact .send hs ((agreement _ _ _ _ hs).mpr h) (ih tail next)
    · simp at run
      subst n
      exact .stop hs ((agreement _ _ _ _ hs).mpr (by assumption))
    · contradiction

structure Record where
  observed : List Nat
  grants : Nat
  stopped : Bool
  accepted : Bool
deriving Repr

def matchesRecord (r : Record) : Bool :=
  r.observed.all (fun s => decide (100 ≤ s)) &&
  BudgetGateIL.run false 0 r.observed == some r.grants &&
  r.stopped == (r.observed.getLast? == some 417) &&
  r.accepted == GrantPhases.pending 0 r.observed

theorem checked (r : Record) (h : matchesRecord r = true) :
    Trace false 0 r.observed r.grants ∧
    BloodGrant.run false 0 r.observed = some r.grants ∧
    BudgetGateIL.run false 0 r.observed = some r.grants ∧
    r.grants ≤ 1 ∧
    (r.accepted = true ↔ GrantPhases.accepted false 0 r.observed) ∧
    (r.stopped = true ↔ r.observed.getLast? = some 417) := by
  simp [matchesRecord] at h
  obtain ⟨⟨⟨valid,run⟩,stop⟩,success⟩ := h
  have t := reconstruct _ valid run
  refine ⟨t,(BloodGrant.trace t).1,run,(release t).1,?_,?_⟩
  · rw [success]; exact (GrantPhases.both _ _).2
  · simp [stop]

#print axioms reconstruct
#print axioms checked
end UploadHistory
