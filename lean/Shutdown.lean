import Std

namespace Shutdown

-- The trace begins at the stop gate. Each exchange has a unique identity,
-- including pipelined requests on the same socket. retire covers both
-- normal completion and independent failures such as a phase timeout.
inductive Event where
  | attempt (id : Nat)
  | progress (id : Nat)
  | retire (id : Nat)
  | tick (dt : Nat)
  deriving DecidableEq

def duration : Event → Nat
  | .tick dt => dt
  | _ => 0

-- Compare one transition of the candidate with two independent observations.
-- A candidate may discard all bookkeeping at expiry.
structure Refines {S : Type} (step : S → Event → S)
    (left : S → Nat) (live : S → Nat → Prop) : Prop where
  clock : ∀ s e, left (step s e) = left s - duration e
  gate : ∀ s e i, live (step s e) i ↔
    live s i ∧ e ≠ .retire i ∧ duration e < left s

-- A separate history specification uses the original grace and membership
-- in the original admission set. No transition function appears on the right.
theorem exact {S : Type} {step : S → Event → S}
    {left : S → Nat} {live : S → Nat → Prop}
    (r : Refines step left live) (xs : List Event) (s : S) (i : Nat)
    (valid : live s i → 0 < left s) :
    live (xs.foldl step s) i ↔
      live s i ∧ .retire i ∉ xs ∧ (xs.map duration).sum < left s := by
  induction xs generalizing s with
  | nil => simp; exact valid
  | cons e xs ih =>
    have v : live (step s e) i → 0 < left (step s e) := by
      rw [r.gate, r.clock]
      intro h
      omega
    rw [List.foldl_cons, ih _ v, r.gate, r.clock]
    simp only [List.mem_cons, not_or, List.map_cons, List.sum_cons]
    constructor
    · rintro ⟨⟨h, ne, _⟩, mem, lt⟩
      exact ⟨h, ⟨Ne.symm ne, mem⟩, by omega⟩
    · rintro ⟨h, ⟨ne, mem⟩, lt⟩
      exact ⟨⟨h, Ne.symm ne, by omega⟩, mem, by omega⟩

-- A writer finishing on a different socket cannot change this writer's
-- permission, even halfway through a history. Preserve all clock events.
theorem otherRetires {S : Type} {step : S → Event → S}
    {left : S → Nat} {live : S → Nat → Prop}
    (r : Refines step left live) (before after : List Event) (s : S) (i j : Nat)
    (different : i ≠ j) (valid : live s i → 0 < left s) :
    live ((before ++ .retire j :: after).foldl step s) i ↔
      live ((before ++ after).foldl step s) i := by
  rw [exact r _ s i valid, exact r _ s i valid]
  have skip (a b : List Nat) : (a ++ 0 :: b).sum = (a ++ b).sum := by
    induction a with
    | nil => simp
    | cons x xs ih => simp [ih]
  simp [duration, different, skip]

end Shutdown
