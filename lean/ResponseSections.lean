import FieldValue
import InterruptedTrailers

namespace ResponseSections
open Chunks TrailerBody InterruptedTrailers

-- Start after a validated status line, with chunked framing selected.
-- RFC 9110 §6.5.1. Preserve each occurrence and its section of origin.
structure Reply where
  headers : Fields
  content : Bytes
  trailers : Fields

def decode (fuel : Nat) (input : Bytes) : Option (Reply × Bytes) := do
  let (hs, rest) ← TrailerPairs.read input
  let (body, ts, tail) ← parse fuel rest
  let headers := hs.map FieldValue.normalize
  let trailers := ts.map FieldValue.normalize
  return (⟨headers, body, trailers⟩, tail)

-- Appending bytes can extend the untouched suffix only. A larger step
-- budget cannot change the result for an already complete response.
theorem append (fuel extra : Nat) (input more : Bytes) (r : Reply) (tail : Bytes)
    (ok : decode fuel input = some (r, tail)) :
    decode (fuel + extra) (input ++ more) = some (r, tail ++ more) := by
  unfold decode at *
  cases head : TrailerPairs.read input with
  | none => simp [head] at ok
  | some pair =>
    obtain ⟨hs, rest⟩ := pair
    rw [appendFields _ _ _ _ head]
    cases body : parse fuel rest with
    | none => simp [head, body] at ok
    | some result =>
      obtain ⟨data, ts, suffix⟩ := result
      simp only [Option.bind_eq_bind, Option.some_bind, appendInput fuel extra rest more data ts suffix body]
      simp [head, body] at ok
      obtain ⟨rfl, rfl⟩ := ok
      rfl

-- A reference receiver retries on a larger buffer, stopping at the first
-- complete result even when the last packet contains another response.
def receive (fuel : Nat) (buf : Bytes) (packets : List Bytes) : Option (Reply × Bytes) :=
  match decode fuel buf with
  | some (r, tail) => some (r, tail ++ packets.flatten)
  | none =>
    match packets with
    | [] => none
    | p :: ps => receive fuel (buf ++ p) ps

theorem segmentation (fuel : Nat) (buf : Bytes) (packets : List Bytes) :
    receive fuel buf packets = decode fuel (buf ++ packets.flatten) := by
  induction packets generalizing buf with
  | nil =>
    rw [receive]
    cases h : decode fuel buf <;> simp [h]
  | cons p ps ih =>
    rw [receive]
    cases h : decode fuel buf with
    | none => simp [ih]
    | some pair =>
      obtain ⟨r, tail⟩ := pair
      exact (append fuel 0 buf (p :: ps).flatten r tail h).symm

def normalized (fs : List TrailerPairs.Field) :=
  fs.map fun f => FieldValue.normalize (f.name, f.value)

theorem complete (hs ts : List TrailerPairs.Field) (ws : List Bytes) (tail : Bytes)
    (packets : List Bytes)
    (wire : packets.flatten = TrailerPairs.write hs ++
      frame (Writes.chunks ws) (TrailerPairs.write ts ++ tail)) :
    receive ((Writes.chunks ws).length + 1) [] packets =
      some (⟨normalized hs, ws.flatten, normalized ts⟩, tail) := by
  rw [segmentation, List.nil_append, wire]
  unfold decode
  rw [TrailerPairs.pairsAndSuffix]
  simp [TrailerBody.complete, normalized, Function.comp_def]

-- Includes prefixes that end in the initial headers or inside a chunk.
theorem everyCut (hs ts : List TrailerPairs.Field) (cs : List Chunk)
    (packets : List Bytes) (missing : Bytes) (fuel : Nat)
    (wire : packets.flatten ++ missing = TrailerPairs.write hs ++ frame cs (TrailerPairs.write ts))
    (lost : missing ≠ []) :
    receive fuel [] packets = none := by
  rw [segmentation, List.nil_append]
  cases h : decode fuel packets.flatten with
  | none => rfl
  | some pair =>
    obtain ⟨r, tail⟩ := pair
    have extended := append fuel (cs.length + 1) _ missing r tail h
    have last := TrailerPairs.pairsAndSuffix ts []
    rw [List.append_nil] at last
    rw [wire, decode, TrailerPairs.pairsAndSuffix] at extended
    simp [delegate cs (TrailerPairs.write ts) (fuel + (cs.length + 1)) (by omega), last, lost] at extended

-- A flattened list, exact body and untouched suffix are insufficient.
def flatten (r : Reply) (tail : Bytes) := (r.headers ++ r.trailers, r.content, tail)

theorem ambiguous (hs ts : Fields) (data tail : Bytes) (hasTrailers : ts ≠ []) :
    let good : Reply := ⟨hs, data, ts⟩
    let merged : Reply := ⟨hs ++ ts, data, []⟩
    flatten good tail = flatten merged tail ∧ good ≠ merged := by
  simp [flatten, hasTrailers]

#print axioms append
#print axioms segmentation
#print axioms complete
#print axioms everyCut
#print axioms ambiguous
end ResponseSections
