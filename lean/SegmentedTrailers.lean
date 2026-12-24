import InterruptedTrailers

namespace SegmentedTrailers
open Chunks TrailerBody InterruptedTrailers

-- Reference receiver, deliberately retaining the buffer. Once the first
-- message is complete, preserve both buffered and still unread input.
def receive (fuel : Nat) (buf : Bytes) (packets : List Bytes) : Option Outcome :=
  match parse fuel buf with
  | some (data,fields,tail) => some (data,fields,tail ++ packets.flatten)
  | none =>
    match packets with
    | [] => none
    | p :: ps => receive fuel (buf ++ p) ps

theorem segmentation (fuel : Nat) (buf : Bytes) (packets : List Bytes) :
    receive fuel buf packets = parse fuel (buf ++ packets.flatten) := by
  induction packets generalizing buf with
  | nil =>
    rw [receive]
    cases h : parse fuel buf <;> simp [h]
  | cons p ps ih =>
    rw [receive]
    cases h : parse fuel buf with
    | none => simp [ih]
    | some result =>
      obtain ⟨data,fields,tail⟩ := result
      exact (appendInput fuel 0 buf (p::ps).flatten data fields tail h).symm

theorem roundTripPackets (writes : List Bytes) (fields : List TrailerPairs.Field)
    (packets : List Bytes) (next : Bytes)
    (wire : packets.flatten =
      frame (Writes.chunks writes) (TrailerPairs.write fields ++ next)) :
    receive ((Writes.chunks writes).length+1) [] packets =
      some (writes.flatten,fields.map (fun f => (f.name,f.value)),next) := by
  rw [segmentation,List.nil_append,wire,complete]

theorem interruptedPackets (cs : List Chunk) (fs : List TrailerPairs.Field)
    (packets : List Bytes) (missing : Bytes) (fuel : Nat)
    (wire : packets.flatten ++ missing = frame cs (TrailerPairs.write fs))
    (lost : missing ≠ []) :
    receive fuel [] packets = none := by
  rw [segmentation,List.nil_append]
  exact everyCut cs fs _ _ wire lost fuel

#print axioms segmentation
#print axioms roundTripPackets
#print axioms interruptedPackets
end SegmentedTrailers

namespace SegmentedTrailers
open Chunks TrailerBody

-- Negative control. A receiver can consume one message correctly yet
-- discard the beginning of the next request in the same read.
def loseBuffered (buf : Bytes) (unread : List Bytes) : Option Outcome :=
  (parse 1 buf).map (fun result => (result.1,result.2.1,unread.flatten))

theorem lostG :
    let message := frame [] (TrailerPairs.write [])
    loseBuffered message [[71]] = some ([],[],[71]) ∧
    loseBuffered (message ++ [71]) [] = some ([],[],[]) ∧
    receive 1 [] [message ++ [71]] = some ([],[],[71]) := by
  exact ⟨rfl,rfl,rfl⟩

#print axioms lostG
end SegmentedTrailers
