import Shutdown
import PhaseClock

namespace ReadShutdown

-- Host bookkeeping and the decoder see the same elapsed time. The body
-- clock also accounts for work before shutdown. Progress renews neither.
open Shutdown

theorem permitted {S : Type} {step : S → Event → S}
    {left : S → Nat} {live : S → Nat → Prop}
    (r : Refines step left live) (s : S) (i : Nat) (xs : List Event)
    (valid : live s i → 0 < left s)
    (limit : Nat) (positive : 0 < limit) (prior : List Nat) :
    (live (xs.foldl step s) i ∧
      PhaseClock.remaining limit (prior ++ xs.map duration) ≠ none) ↔
    (live s i ∧ .retire i ∉ xs ∧
      (xs.map duration).sum < min (left s) (limit - prior.sum)) := by
  have add (a b : List Nat) : (a ++ b).sum = a.sum + b.sum := by
    induction a with
    | nil => simp
    | cons x xs ih => simp [ih, Nat.add_assoc]
  rw [Shutdown.exact r xs s i valid, PhaseClock.absolute _ positive, add]
  split
  · rename_i lt
    have bounds : (xs.map duration).sum < min (left s) (limit - prior.sum) ↔
        (xs.map duration).sum < left s := by omega
    simp [bounds]
  · rename_i ge
    have expired : ¬ (xs.map duration).sum < min (left s) (limit - prior.sum) := by omega
    simp [expired]

-- A host may still be draining while a read has already expired.
-- At this instant a fresh body timer would admit one more byte.
theorem renewed (prior elapsed limit grace : Nat)
    (old : prior + elapsed ≥ limit) (recent : elapsed < limit)
    (during : elapsed < grace) :
    PhaseClock.remaining limit [prior, elapsed] = none ∧
    PhaseClock.remaining limit [elapsed] ≠ none ∧ elapsed < grace := by
  rw [PhaseClock.absolute _ (by omega), PhaseClock.absolute _ (by omega)]
  simp [old, recent, during, show ¬ prior + elapsed < limit by omega]

#print axioms permitted
#print axioms renewed
end ReadShutdown
