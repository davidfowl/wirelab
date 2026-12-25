import Std

namespace Recheck

-- #157 starts in Wire.Fill's idle cancellation handler. The cancelled read
-- consumed nothing. A sole reader owns the FIFO. DataAvailable samples the
-- bytes already queued. More may arrive between sampling and receiving.
-- 'head' identifies the original live token, including its existing deadline.
-- A successful receive copies a positive prefix, possibly a short read.
abbrev Bytes := List UInt8

structure Read where
  token : Nat
  copied : Bytes
  pending : Bytes

def worker (recheck : Bool) (head : Nat) (queued later : Bytes) (width : Nat) :
    Option Read :=
  if recheck && !queued.isEmpty then
    let wire := queued ++ later
    some ⟨head, wire.take width, wire.drop width⟩
  else none

-- Independent requirement expressed over the delivered fragments, including
-- empty fragments. Only bytes present at the final check can trigger a retry.
theorem retries (head width : Nat) (chunks : List Bytes) (later : Bytes) :
    (worker true head chunks.flatten later width).isSome = true ↔
      ∃ part ∈ chunks, part ≠ [] := by
  have h : chunks.flatten = [] ↔ ∀ part ∈ chunks, part = [] := by
    induction chunks with
    | nil => simp
    | cons x xs ih => simp [ih]
  simp [worker, h]

-- Irrespective of fragmentation or how far the receive gets, the caller
-- sees an initial byte, retains the suffix in order and keeps its token.
theorem preserve (head width : Nat) (chunks : List Bytes) (later : Bytes)
    (nonempty : ∃ part ∈ chunks, part ≠ []) (positive : 0 < width) :
    ∃ r, worker true head chunks.flatten later width = some r ∧
      r.token = head ∧ r.copied ≠ [] ∧ r.copied ++ r.pending = chunks.flatten ++ later := by
  have someRead := (retries head width chunks later).mpr nonempty
  cases eq : chunks.flatten with
  | nil => simp [eq, worker] at someRead
  | cons b rest =>
    refine ⟨⟨head, ((b :: rest) ++ later).take width, ((b :: rest) ++ later).drop width⟩,
      rfl, rfl, ?_, List.take_append_drop ..⟩
    cases width with
    | zero => omega
    | succ n => simp

-- The old #151 outcome and the remaining gap use the same eventual bytes.
-- There is no promise of a receive after the last empty sample, even when
-- the complete GET reaches the peer before receive shutdown.
theorem finalGap (head width : Nat) (get : Bytes) (sent : get ≠ []) :
    worker false head get [] width = none ∧
    (worker true head get [] width).isSome = true ∧
    worker true head [] get width = none := by
  simp [worker, sent]

#print axioms retries
#print axioms preserve
#print axioms finalGap
end Recheck
