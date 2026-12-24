import FieldNameBytes
import SegmentedTrailers

namespace TrailerObservation
open Chunks TrailerBody SegmentedTrailers

-- Independent reference from Lean's character library.
def lower (b : UInt8) : UInt8 := UInt8.ofNat (Char.ofNat b.toNat).toLower.toNat

-- The matched Blood IR branches on unsigned comparisons. Its add nuw
-- cannot return a defined byte if the addition overflows.
def emitted (b : UInt8) : Option UInt8 :=
  let n := b.toNat
  if FieldNameBytes.low ≤ n ∧ n ≤ FieldNameBytes.high then
    if n + FieldNameBytes.delta < 256 then some (UInt8.ofNat (n + FieldNameBytes.delta))
    else none
  else some b

set_option maxRecDepth 4096 in
theorem correct (b : UInt8) : emitted b = some (lower b) := by
  have all : ∀ k : Fin 256, emitted (UInt8.ofNat k.val) = some (lower (UInt8.ofNat k.val)) := by
    decide
  simpa using all ⟨b.toNat, b.toNat_lt⟩

theorem name (bs : Bytes) : bs.mapM emitted = some (bs.map lower) := by
  induction bs with
  | nil => rfl
  | cons b bs ih => simp [List.mapM_cons, correct, ih]

def trim (v : Bytes) : Bytes :=
  let ows := fun b : UInt8 => b == 32 || b == 9
  ((v.dropWhile ows).reverse.dropWhile ows).reverse

def normalize (p : Bytes × Bytes) := (p.1.map lower, trim p.2)

def capture (p : Bytes × Bytes) : Option (Bytes × Bytes) := do
  let n ← p.1.mapM emitted
  return (n, trim p.2)

theorem ordered (fs : Fields) : fs.mapM capture = some (fs.map normalize) := by
  induction fs with
  | nil => rfl
  | cons f fs ih =>
    rw [List.mapM_cons, ih]
    simp [capture, name, normalize]

-- Only complete trailer sections contribute fields. Initial headers may
-- include a declaration or a field with the very same name.
def observe (_headers : Fields) (fuel : Nat) (packets : List Bytes) : Option Outcome := do
  let (body, fs, rest) ← receive fuel [] packets
  let trailers ← fs.mapM capture
  return (body, trailers, rest)

theorem complete (headers : Fields) (writes : List Bytes) (fields : List TrailerPairs.Field)
    (packets : List Bytes) (next : Bytes)
    (wire : packets.flatten = frame (Writes.chunks writes) (TrailerPairs.write fields ++ next)) :
    observe headers ((Writes.chunks writes).length+1) packets =
      some (writes.flatten, fields.map (fun f => normalize (f.name, f.value)), next) := by
  unfold observe
  rw [roundTripPackets writes fields packets next wire]
  simp [ordered, Function.comp_def]

theorem incomplete (headers : Fields) (cs : List Chunk) (fs : List TrailerPairs.Field)
    (packets : List Bytes) (missing : Bytes) (fuel : Nat)
    (wire : packets.flatten ++ missing = frame cs (TrailerPairs.write fs))
    (lost : missing ≠ []) :
    observe headers fuel packets = none := by
  unfold observe
  rw [interruptedPackets cs fs packets missing fuel wire lost]
  rfl

-- x-note and end in ASCII. The examples test for a matching occurrence.
def note : Bytes × Bytes := ([120,45,110,111,116,101], [101,110,100])

def signal (result : Option Outcome) : Option Bool :=
  result.map (fun r => r.2.1.contains note)

theorem signaled (headers : Fields) (writes : List Bytes) (fields : List TrailerPairs.Field)
    (packets : List Bytes) (next : Bytes)
    (wire : packets.flatten = frame (Writes.chunks writes) (TrailerPairs.write fields ++ next)) :
    signal (observe headers ((Writes.chunks writes).length+1) packets) = some true ↔
      ∃ f ∈ fields, f.name.map lower = note.1 ∧ trim f.value = note.2 := by
  rw [complete headers writes fields packets next wire]
  simp [signal, List.mem_map, normalize, note]

#print axioms signaled
#print axioms correct
#print axioms name
#print axioms ordered
#print axioms complete
#print axioms incomplete
end TrailerObservation
