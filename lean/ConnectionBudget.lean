import Std

/-!
# One connection budget shared by listeners and hosted streams (#448)

A history orders atomic operations on a single budget. Each live occurrence
stands for a distinct reservation. The caller must remove its own occurrence
once, after cleanup, including on failed startup. An independent hosted call
holds one slot. A listener holds MaxConnections until the listener and its
peers finish, even after it has stopped accepting.

We assume validated limits, a local slot bound through teardown, and no
arithmetic overflow. The model counts service slots, excluding the listen
backlog. It does not prove atomicity, cleanup, or progress of a server build.
-/
namespace ConnectionBudget

-- Return both the admission decision and the balance after that decision.
def reserve (free cost : Nat) : Bool × Nat :=
  if cost ≤ free then (true, free - cost) else (false, free)

inductive Owner where
  | listener (limit used : Nat) (draining : Bool) (bound : used ≤ limit)
  | hosted

def configured : Owner → Nat
  | .listener limit _ _ _ => limit
  | .hosted => 1

def occupied : Owner → Nat
  | .listener _ used _ _ => used
  | .hosted => 1

def total (count : Owner → Nat) (live : List Owner) : Nat :=
  (live.map count).sum

inductive Fresh : Owner → Prop where
  | listener (limit : Nat) : Fresh (.listener limit 0 false (Nat.zero_le _))
  | hosted : Fresh .hosted

inductive Finished : Owner → Prop where
  | listener (limit : Nat) : Finished (.listener limit 0 true (Nat.zero_le _))
  | hosted : Finished .hosted

-- Neither closing admission nor observing zero peers alone permits a refund.
theorem listenerFinished (limit used : Nat) (draining : Bool) (bound : used ≤ limit) :
    Finished (.listener limit used draining bound) ↔ draining = true ∧ used = 0 := by
  constructor
  · intro h
    cases h
    exact ⟨rfl, rfl⟩
  · rintro ⟨rfl, rfl⟩
    exact .listener _

-- A local accept or retirement changes only occupancy. Stopping admission
-- changes neither count. A release can select any finished owner in the list.
inductive Reachable (capacity : Nat) : Nat → List Owner → Prop where
  | empty : Reachable capacity capacity []
  | admit {free live owner rest} : Reachable capacity free live → Fresh owner →
      reserve free (configured owner) = (true, rest) →
      Reachable capacity rest (owner :: live)
  | refuse {free live owner rest} : Reachable capacity free live → Fresh owner →
      reserve free (configured owner) = (false, rest) →
      Reachable capacity rest live
  | accept {free left right limit used bound} :
      Reachable capacity free (left ++ .listener limit used false bound :: right) →
      (room : used + 1 ≤ limit) →
      Reachable capacity free (left ++ .listener limit (used + 1) false room :: right)
  | retire {free left right limit used draining bound} :
      Reachable capacity free (left ++ .listener limit (used + 1) draining bound :: right) →
      Reachable capacity free (left ++ .listener limit used draining (by omega) :: right)
  | stop {free left right limit used bound} :
      Reachable capacity free (left ++ .listener limit used false bound :: right) →
      Reachable capacity free (left ++ .listener limit used true bound :: right)
  | release {free left right owner} :
      Reachable capacity free (left ++ owner :: right) → Finished owner →
      Reachable capacity (free + configured owner) (left ++ right)

private theorem append (count : Owner → Nat) (xs ys : List Owner) :
    total count (xs ++ ys) = total count xs + total count ys := by
  induction xs with
  | nil => simp [total]
  | cons x xs ih =>
    simp [total, Nat.add_assoc] at ih ⊢
    rw [ih]

private theorem cons (count : Owner → Nat) (x : Owner) (xs : List Owner) :
    total count (x :: xs) = count x + total count xs := by
  simp [total]

theorem conserved {capacity free live} (r : Reachable capacity free live) :
    free + total configured live = capacity := by
  induction r with
  | empty => simp [total]
  | admit _ _ decision ih | refuse _ _ decision ih =>
    unfold reserve at decision
    split at decision <;> simp [cons] at decision ⊢ <;> omega
  | accept _ _ ih | retire _ ih | stop _ ih | release _ _ ih =>
    simp only [append, cons, configured] at ih ⊢
    omega

-- A partially occupied listener cannot lend its unused places to another
-- listener or hosted stream. Compare the decision with all configured slots.
theorem fits {capacity free live} (r : Reachable capacity free live) (cost : Nat) :
    ((reserve free cost).1 = true ↔ total configured live + cost ≤ capacity) ∧
    (reserve free cost = (false, free) ↔ capacity < total configured live + cost) := by
  have := conserved r
  unfold reserve
  split <;> simp <;> omega

theorem bounded {capacity free live} (r : Reachable capacity free live) :
    total occupied live ≤ total configured live ∧ total configured live ≤ capacity := by
  have := conserved r
  refine ⟨?_, by omega⟩
  clear r this
  induction live with
  | nil => exact Nat.le_refl _
  | cons owner live ih =>
    rw [cons, cons]
    apply Nat.add_le_add _ ih
    cases owner with
    | listener _ _ _ bound => exact bound
    | hosted => exact Nat.le_refl _

-- Mutant: return a two-slot listener's charge at stop while one peer stays.
-- Two independent calls then fit the counter. The still-live owners exceed
-- the budget both in retained capacity and in actual service slots.
theorem earlyRefund :
    let draining := Owner.listener 2 1 true (by decide)
    let retained := [Owner.hosted, .hosted, draining]
    Reachable 2 0 [draining] ∧ reserve 0 1 = (false, 0) ∧
    reserve (0 + configured draining) 1 = (true, 1) ∧ reserve 1 1 = (true, 0) ∧
    total configured retained = 4 ∧ total occupied retained = 3 := by
  have start : Reachable 2 0 [.listener 2 0 false (by decide)] :=
    .admit .empty (.listener 2) rfl
  have busy := Reachable.accept (left := []) (right := []) start (by decide)
  exact ⟨Reachable.stop (left := []) (right := []) busy, rfl, rfl, rfl, rfl, rfl⟩

#print axioms listenerFinished
#print axioms conserved
#print axioms fits
#print axioms bounded
#print axioms earlyRefund
end ConnectionBudget
