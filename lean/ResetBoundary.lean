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
