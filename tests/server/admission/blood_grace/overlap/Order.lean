import Std

namespace GraceOverlap

-- Decision model in ms. Six active slots and two waiting slots give a
-- share of one. Assume a full listener, a queued peer, empty receives,
-- no GIVEN_UP slot and no intervening release. Both workers see the
-- same two marks and reply flags, but can sample different times.
-- This does not model publication races or prove compiled behavior.
structure Wait where
  start : Nat
  answered : Bool
  slot : Nat

def due (w : Wait) : Nat := w.start + if w.answered then 300 else 100

-- For a share of one, no other wait can count ahead of this worker.
-- The parent's ranked policy skips older protected post-reply waits.
def ranked (now : Nat) (mine other : Wait) : Prop :=
  due mine ≤ now ∧
  ¬ (other.start < mine.start ∧ (other.answered = false ∨ due other ≤ now))

def ahead (a b : Wait) : Prop :=
  due a < due b ∨ (due a = due b ∧ a.slot < b.slot)

def fixed (now : Nat) (mine other : Wait) : Prop :=
  due mine ≤ now ∧ ¬ ahead other mine

-- The tie breaker still gives a unique winner for equal due times.
-- Neither the rank nor its comparison depends on the worker's scan time.
theorem uniqueDueWinner (a b : Wait) (first second : Nat) (distinct : a.slot ≠ b.slot) :
    ¬ (fixed first a b ∧ fixed second b a) := by
  unfold fixed ahead
  omega

theorem tie (a b : Wait) (now : Nat) (same : due a = due b)
    (lower : a.slot < b.slot) (ready : due a ≤ now) :
    fixed now a b ∧ ¬ fixed now b a := by
  unfold fixed ahead
  omega

-- Both rules select only the ready wait while its rival is protected.
theorem early (old young : Wait) (now : Nat)
    (answered : old.answered = true)
    (ready : due young ≤ now) (protectedAge : now < due old) :
    ranked now young old ∧ ¬ ranked now old young ∧
    fixed now young old ∧ ¬ fixed now old young := by
  unfold ranked fixed ahead
  simp only [answered, Bool.true_eq_false, false_or]
  omega

-- Times relative to the start of the older wait. The younger worker
-- pauses after selection at 150 ms, before publishing its decision.
-- By the second scan the older worker has just reached its own floor.
def old : Wait := ⟨0, true, 0⟩
def young : Wait := ⟨25, false, 1⟩

theorem overlapping :
    due young = 125 ∧ due old = 300 ∧
    ranked 150 young old ∧ ranked 300 old young ∧
    fixed 150 young old ∧ fixed 300 young old ∧ ¬ fixed 300 old young := by
  unfold ranked fixed ahead due old young
  decide

#print axioms uniqueDueWinner
#print axioms tie
#print axioms early
#print axioms overlapping
end GraceOverlap
