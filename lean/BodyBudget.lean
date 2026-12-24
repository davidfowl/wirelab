import StreamLength

namespace BodyBudget
open StreamLength

-- Each successful reservation adds one live charge. Returning a charge
-- consumes one occurrence, in any completion order. Rejection changes nothing.
inductive Reachable (debit : Debit) (capacity : Nat) : Nat → List Nat → Prop
  | empty : Reachable debit capacity capacity []
  | admit {free rest n live} : Reachable debit capacity free live →
      debit free n = some rest → Reachable debit capacity rest (n :: live)
  | release {free before after n} : Reachable debit capacity free (before ++ n :: after) →
      Reachable debit capacity (free + n) (before ++ after)

private theorem sumAppend (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [ih, Nat.add_assoc]

theorem conserved {debit : Debit} (h : Refines debit) {capacity free live}
    (r : Reachable debit capacity free live) : free + live.sum = capacity := by
  induction r with
  | empty => simp
  | admit _ accepted ih =>
    rw [h] at accepted
    split at accepted
    · simp only [Option.some.injEq] at accepted
      rw [List.sum_cons]
      omega
    · contradiction
  | release _ ih =>
    simp only [sumAppend, List.sum_cons] at *
    omega

-- Compare the operational decision against the independently stated total.
theorem fits {debit : Debit} (h : Refines debit) {capacity free live}
    (r : Reachable debit capacity free live) (n : Nat) :
    (debit free n).isSome = true ↔ live.sum + n ≤ capacity := by
  have := conserved h r
  rw [h]
  split <;> simp <;> omega

-- Two requests can observe an exact balance without reading the counter.
-- A refusal changes nothing. If the fitting request comes first, its debit
-- must leave no capacity for even one more byte.
theorem probes {debit : Debit} (h : Refines debit) (free n : Nat) :
    (debit free (n+1) = none ∧ (debit free n).isSome = true ↔ free = n) ∧
    ((∃ left, debit free n = some left ∧ debit left 1 = none) ↔ free = n) := by
  unfold Refines at h
  constructor
  · rw [h, h]
    split <;> split <;> simp <;> omega
  · constructor
    · rintro ⟨left, accepted, refused⟩
      rw [h] at accepted refused
      split at accepted
      · have eq := Option.some.inj accepted
        split at refused
        · contradiction
        · omega
      · contradiction
    · intro eq
      subst free
      exact ⟨0, by simp [h], by simp [h]⟩

inductive Within : List Nat → List Nat → Prop
  | nil : Within [] []
  | cons {n k ns ks} : n ≤ k → Within ns ks → Within (n :: ns) (k :: ks)

-- The caller must also justify this per-request relation, including
-- every intermediate chunk. The theorem counts decoded content once.
theorem bounded {debit : Debit} (h : Refines debit) {capacity free live received}
    (r : Reachable debit capacity free live)
    (within : Within received live) :
    received.sum ≤ capacity := by
  have total : received.sum ≤ live.sum := by
    clear r
    induction within with
    | nil => simp
    | cons head _ ih => simp only [List.sum_cons]; omega
  have := conserved h r
  omega

-- Guarding two debits separately against a stale snapshot loses the bound.
example : ∃ capacity a b : Nat, a ≤ capacity ∧ b ≤ capacity ∧ capacity < a + b :=
  ⟨4, 2, 3, by decide⟩

#print axioms conserved
#print axioms fits
#print axioms bounded
#print axioms probes
end BodyBudget
