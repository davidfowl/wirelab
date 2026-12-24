import VectoredWrite
import PhaseClock

namespace PipelineWrite
open VectoredWrite

-- Split a flattened batch anywhere, including on a request boundary.
-- The transport is assumed to consume exactly the prefix it acknowledges.
theorem exactPrefix (first rest : Bytes) (pos : Nat) (counts : List Nat) :
    sent first rest pos counts = ((first ++ rest).drop pos).take counts.sum := by
  induction counts generalizing pos with
  | nil => simp [sent]
  | cons n ns ih =>
    rw [sent, resume, ih, List.sum_cons, List.take_add, List.drop_drop]

theorem boundary (first rest : Bytes) (counts : List Nat)
    (cut : counts.sum = first.length) :
    sent first rest 0 counts = first ∧ pending first rest counts.sum = rest := by
  rw [exactPrefix, resume, cut, List.drop_zero]
  simp

-- A failed sender knows which prefix was accepted locally. It cannot infer
-- that a peer has processed that prefix or that a retry is harmless.
theorem replay (first rest : Bytes) (counts : List Nat)
    (positive : 0 < counts.sum) (fits : counts.sum ≤ (first ++ rest).length) :
    sent first rest 0 counts ++ (first ++ rest) ≠ first ++ rest := by
  rw [exactPrefix, List.drop_zero]
  intro same
  have lengths := congrArg List.length same
  simp only [List.length_append, List.length_take] at lengths fits
  omega

-- Gaps cover writes, interrupted attempts and the final flush. A completed
-- operation can leave no time for the next one, including at exact equality.
def beginRead (limit : Nat) (gaps : List Nat) (flushed cancelled : Bool) : Bool :=
  match PhaseClock.remaining limit gaps with
  | none => false
  | some _ => flushed && !cancelled

theorem permission (limit : Nat) (positive : 0 < limit) (gaps : List Nat)
    (flushed cancelled : Bool) :
    beginRead limit gaps flushed cancelled = true ↔
      gaps.sum < limit ∧ flushed = true ∧ cancelled = false := by
  unfold beginRead
  rw [PhaseClock.absolute limit positive gaps]
  split <;> simp_all <;> omega

theorem late (limit : Nat) (positive : 0 < limit) (gaps suffix : List Nat)
    (expired : limit ≤ gaps.sum) (flushed cancelled : Bool) :
    beginRead limit (gaps ++ suffix) flushed cancelled = false := by
  unfold beginRead
  rw [PhaseClock.noRenewal limit positive gaps suffix expired]

#print axioms exactPrefix
#print axioms boundary
#print axioms replay
#print axioms permission
#print axioms late
end PipelineWrite
