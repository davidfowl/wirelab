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

-- One buffered exchange, from a successful debit to its single refund.
-- The application can finish before the last write, or a timeout can end
-- the exchange while the application is still using the body.
namespace Lifetime

inductive Event
  | start | settle | cleanup

-- Record what the two owners did, independently of the refund algorithm.
-- Events are newest first. Cleanup follows transport completion. Settle
-- means the reservation owner observed completion of the original task.
-- For a failed wait the continuation can observe the fault after cleanup,
-- even if the task finished earlier. Inline calls need no start event.
inductive History : List Event → Bool → Bool → Prop
  | initial : History [] true false
  | start {es} : History es true false → History (.start :: es) true true
  | settle {es openExchange} : History es openExchange true →
      History (.settle :: es) openExchange false
  | cleanup {es running} : History es true running → History (.cleanup :: es) false running

-- Operational model. The exchange has one slot for a suspended handler or
-- producer. Cleanup transfers a pending refund to the task continuation.
inductive Owner
  | exchange | pending | continuation | returned

def step : Owner × Nat → Event → Owner × Nat
  | (.exchange, n), .start => (.pending, n)
  | (.pending, n), .settle => (.exchange, n)
  | (.pending, n), .cleanup => (.continuation, n)
  | (.continuation, n), .settle => (.returned, n+1)
  | (.exchange, n), .cleanup => (.returned, n+1)
  | state, _ => state

def run : List Event → Owner × Nat :=
  List.foldr (fun e s => step s e) (.exchange, 0)

theorem state {es openExchange running} (h : History es openExchange running) :
    run es = (if openExchange then
                if running then (.pending, 0) else (.exchange, 0)
              else if running then (.continuation, 0) else (.returned, 1)) := by
  induction h with
  | initial => rfl
  | start _ ih => simp [run] at ih ⊢; rw [ih]; rfl
  | @settle es active _ ih => cases active <;> simp [run] at ih ⊢ <;> rw [ih] <;> rfl
  | @cleanup es busy _ ih => cases busy <;> simp [run] at ih ⊢ <;> rw [ih] <;> rfl

theorem refunds {es openExchange running} (h : History es openExchange running) :
    (run es).2 = if openExchange || running then 0 else 1 := by
  rw [state h]
  cases openExchange <;> cases running <;> rfl

-- A premature implementation credits the full reservation at cleanup.
-- Its balance is reachable in the counter model even while the task runs.
private def earlyCredit (free cost : Nat) : List Event → Nat
  | .cleanup :: _ => free + cost
  | _ => free

theorem counterAlone {debit : Debit} (h : Refines debit) :
    let events := [Event.cleanup, .start]
    Reachable debit 4 1 [3] ∧ Reachable debit 4 (earlyCredit 1 3 events) [] ∧
      earlyCredit 1 3 events = 4 ∧ History events false true ∧ (run events).2 = 0 := by
  have charged : Reachable debit 4 1 [3] :=
    .admit .empty (by rw [h]; rfl)
  have active := History.cleanup (History.start History.initial)
  exact ⟨charged, Reachable.release (before := []) (after := []) (n := 3) charged,
         rfl, active, refunds active⟩

-- Why serial dispatch matters. Start two tasks, settle only the first
-- and end the exchange. A single slot would already have refunded.
example : (run [.cleanup, .settle, .start, .start]).2 = 1 ∧
    ∀ a b, ¬ History [.cleanup, .settle, .start, .start] a b := by
  refine ⟨rfl, ?_⟩
  intro a b h
  cases h with
  | cleanup h => cases h with
    | settle h => cases h with
      | start h => cases h

#print axioms refunds
#print axioms counterAlone
end Lifetime

#print axioms conserved
#print axioms fits
#print axioms bounded
#print axioms probes
end BodyBudget
