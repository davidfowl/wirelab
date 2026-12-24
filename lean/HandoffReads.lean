import Relay

namespace HandoffReads
open Handoff Relay

-- Each application read takes at most its capacity from the buffered suffix.
-- A zero-sized read or a cancellation before delivery consumes nothing.
def drain (buffered : Bytes) : List Nat → Bytes × Bytes
  | [] => ([], buffered)
  | n :: ns =>
    let rest := drain (buffered.drop n) ns
    (buffered.take n ++ rest.1, rest.2)

theorem partition (buffered : Bytes) (sizes : List Nat) :
    drain buffered sizes = (buffered.take sizes.sum, buffered.drop sizes.sum) := by
  induction sizes generalizing buffered with
  | nil => simp [drain]
  | cons n ns ih =>
    simp [drain, ih, List.drop_drop, List.take_add]

-- HTTP reads can split inside any field or CRLF. The HTTP buffer has
-- already fetched part of the opaque stream. Later bytes remain on the wire.
theorem ownership (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) (sizes : List Nat) :
    let r := pump .start chunks
    let app := drain r.2 sizes
    r.1 = .detached ∧ app.1 ++ (app.2 ++ later) = early ++ later ∧
      (app.2 = [] ↔ early.length ≤ sizes.sum) := by
  simp [pumpFlat, wire, boundary, partition, ← List.append_assoc]

theorem refused (chunks : List Bytes) (later : Bytes) :
    transfer false chunks later = none := by
  simp [transfer]

#print axioms partition
#print axioms ownership
#print axioms refused
end HandoffReads
