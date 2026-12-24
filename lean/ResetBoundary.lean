import ResetContent
import SegmentedTrailers

namespace ResetBoundary
open Chunks TrailerBody ResetContent

-- Both restricted instruction models must permit publication. The native
-- clauses force precisely that result. Return the entire unconsumed tail.
def read (fuel : Nat) (packets : List Bytes) : Option Bytes := do
  let (data,_,tail) ← SegmentedTrailers.receive fuel [] packets
  if cil 205 data.length == some 1 && blood 205 data.length == 1 then
    some tail
  else none

theorem emptyOnly (data : Bytes) :
    (cil 205 data.length == some 1 && blood 205 data.length == 1) = true ↔ data = [] := by
  rw [Bool.and_eq_true,beq_iff_eq,beq_iff_eq,← publish]
  simp [permitted]

theorem contract (data : Bytes) :
    resetSpec 205 data.length 1 ↔ data = [] := by
  rw [agreement,← publish]
  simp [permitted]

theorem preserve (writes : List Bytes) (fields : List TrailerPairs.Field)
    (packets : List Bytes) (next : Bytes)
    (wire : packets.flatten =
      frame (Writes.chunks writes) (TrailerPairs.write fields ++ next)) :
    read ((Writes.chunks writes).length+1) packets =
      if writes.flatten = [] then some next else none := by
  rw [read,SegmentedTrailers.roundTripPackets writes fields packets next wire]
  change (if (cil 205 writes.flatten.length == some 1 && blood 205 writes.flatten.length == 1) = true then some next else none) = _
  simp only [emptyOnly]

theorem withhold (fields : List TrailerPairs.Field) (packets : List Bytes)
    (missing : Bytes) (fuel : Nat)
    (cut : packets.flatten ++ missing = frame [] (TrailerPairs.write fields))
    (lost : missing ≠ []) : read fuel packets = none := by
  rw [read,SegmentedTrailers.interruptedPackets [] fields packets missing fuel cut lost]
  rfl

-- Misclassifying a 205 as a 204 could publish zero bytes and still
-- violate exact byte ownership. The first byte of the next status is H.
theorem wrongRole :
    let wire : Bytes := [48,13,10,13,10,72]
    read 1 [wire] = some [72] ∧ wire.head? = some 48 := by decide

#print axioms emptyOnly
#print axioms contract
#print axioms preserve
#print axioms withhold
#print axioms wrongRole
end ResetBoundary

namespace ResetBoundary
open Chunks ResetContent

-- After GET with neither length nor transfer coding, all remaining
-- bytes belong to this response. A read returning no data yet is not EOF.
inductive EndSignal where
  | pending | eof | failed
  deriving DecidableEq

inductive Decision (α : Type) where
  | waiting
  | reject
  | publishAndReconnect (unanswered : List α)
  deriving DecidableEq

variable {α : Type}

def count : Nat → List Bytes → Nat
  | n, [] => n
  | n, p :: ps => count (n + p.length) ps

theorem countExact (n : Nat) (ps : List Bytes) :
    count n ps = n + ps.flatten.length := by
  induction ps generalizing n with
  | nil => simp [count]
  | cons p ps ih => simp [count, ih, Nat.add_assoc]

def finish (pending : List α) (ps : List Bytes) (signal : EndSignal) : Decision α :=
  match pending, signal with
  | [], _ => .reject
  | _ :: _, .pending => .waiting
  | _ :: _, .failed => .reject
  | _ :: rest, .eof =>
    let n := count 0 ps
    if cil 205 n == some 1 && blood 205 n == 1 then
      .publishAndReconnect rest
    else .reject

-- The specification uses only the stream, the terminal event and the
-- queue. It does not use a running byte count or either instruction model.
theorem exact (first : α) (rest : List α) (ps : List Bytes) (signal : EndSignal) :
    finish (first :: rest) ps signal =
      match signal with
      | .pending => .waiting
      | .failed => .reject
      | .eof => if ps.flatten = [] then .publishAndReconnect rest else .reject := by
  cases signal with
  | pending | failed => rfl
  | eof => simp only [finish, countExact, Nat.zero_add, emptyOnly]

theorem publication (first : α) (rest next : List α) (ps : List Bytes) (signal : EndSignal) :
    finish (first :: rest) ps signal = .publishAndReconnect next ↔
      signal = .eof ∧ ps.flatten = [] ∧ rest = next := by
  rw [exact]
  cases signal <;> by_cases h : ps.flatten = [] <;> simp [h]

theorem nativeGate (ps : List Bytes) :
    resetSpec 205 (count 0 ps) 1 ↔ ps.flatten = [] := by
  rw [countExact, Nat.zero_add, contract]

theorem noReuse (done closing : Bool) :
    Wire.reusable (Wire.decide (Wire.responseRole false false 205) .absent .absent)
      done closing = false := by
  cases done <;> cases closing <;> rfl

-- A response-looking suffix is content here, even when it is the
-- complete serialization of a response to the outstanding successor.
theorem noSuccessor (first : α) (rest : List α) (ps : List Bytes) (suffix : Bytes)
    (starts : ps.flatten = 72 :: suffix) :
    finish (first :: rest) ps .eof = .reject := by
  simp [exact, starts]

#print axioms countExact
#print axioms exact
#print axioms publication
#print axioms nativeGate
#print axioms noReuse
#print axioms noSuccessor
end ResetBoundary
