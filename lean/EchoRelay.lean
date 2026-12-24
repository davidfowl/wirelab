import Relay

namespace EchoRelay
open Handoff

-- At local FIN, part of an ordered echo has arrived. The path either
-- preserves the remaining read direction or drops that suffix entirely.
def outcome (preserves : Bool) (received queued : List Bytes) : Bytes :=
  received.flatten ++ if preserves then queued.flatten else []

theorem exact (received queued : List Bytes) (payload : Bytes)
    (ordered : received.flatten ++ queued.flatten = payload) :
    (∀ p, outcome p received queued = payload) ↔
      received.flatten.length = payload.length := by
  subst payload
  constructor
  · intro all
    simpa [outcome] using congrArg List.length (all false)
  · intro count p
    have empty : queued.flatten = [] := by
      apply List.eq_nil_of_length_eq_zero
      rw [List.length_append] at count
      omega
    simp [outcome, empty]

-- Instantiate at an arbitrary two-hop HTTP boundary. The transfer
-- premise concerns HTTP bytes. The ordered echo premise is independent.
theorem afterSwitch (fs gs : List Field) (up : List Bytes) (early later : Bytes)
    (hu : up.flatten = fieldBlock fs ++ early)
    (deliver : Bytes → List Bytes) (hd : ∀ xs, (deliver xs).flatten = xs)
    (received queued : List Bytes)
    (ordered : received.flatten ++ queued.flatten = early ++ later)
    (count : received.flatten.length = (early ++ later).length) (p : Bool) :
    Relay.relay true true up later gs deliver = some (outcome p received queued) := by
  rw [Relay.twoHops fs gs up early later true true hu deliver hd,
      (exact received queued (early ++ later) ordered).mpr count p]
  rfl

-- A byte count is insufficient when the ordered-prefix assumption fails.
theorem repeatByte :
    ([0, 0] : Bytes).length = ([0, 255] : Bytes).length ∧
      outcome false [[0, 0]] [] ≠ [0, 255] := by decide

#print axioms exact
#print axioms afterSwitch
#print axioms repeatByte
end EchoRelay
