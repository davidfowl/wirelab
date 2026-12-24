import Relay
import Upgrade

namespace HandoffDecision
open Handoff

-- Inputs describe an already parsed response head after interim processing.
-- The last argument flags Content-Length or Transfer-Encoding, not content.
abbrev Gate := Bool → Nat → Bool → Bool → Nat → Bool → Bool

def Refines (gate : Gate) : Prop :=
  ∀ tunnel status closing nominated summary framed,
    gate tunnel status closing nominated summary framed = true ↔
    closing = false ∧
      (if tunnel then 200 ≤ status ∧ status < 300
       else status = 101 ∧ nominated = true ∧ summary = 1 ∧ framed = false)

-- The independent rule speaks about the actual list of classified layers,
-- without using the implementation's state numbers.
def authorized (tunnel : Bool) (status : Nat) (closing nominated : Bool)
    (lines : List (List Upgrade.Item)) (framed : Bool) : Prop :=
  closing = false ∧
    (if tunnel then 200 ≤ status ∧ status < 300
     else status = 101 ∧ nominated = true ∧ Upgrade.values lines.flatten = [true] ∧ framed = false)

def state (lines : List (List Upgrade.Item)) : Nat :=
  Upgrade.index (Upgrade.run Upgrade.step .noneYet lines.flatten)

theorem classified (lines : List (List Upgrade.Item)) :
    state lines = 1 ↔ Upgrade.values lines.flatten = [true] := by
  rw [← Upgrade.selection]
  unfold state
  cases Upgrade.run Upgrade.step .noneYet lines.flatten <;> decide

-- An empty authorized stream is some [], distinct from no stream at all.
open scoped Classical in
theorem owner {gate : Gate} (valid : Refines gate)
    (tunnel : Bool) (status : Nat) (closing nominated : Bool)
    (lines : List (List Upgrade.Item)) (framed : Bool)
    (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) :
    Relay.transfer (gate tunnel status closing nominated (state lines) framed) chunks later =
      (if authorized tunnel status closing nominated lines framed then some (early ++ later) else none) := by
  unfold Refines at valid
  simp [Relay.transfer, Relay.pumpFlat, wire, boundary, valid, classified, authorized]

#print axioms classified
#print axioms owner
end HandoffDecision
