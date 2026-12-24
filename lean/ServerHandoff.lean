import Relay
import Upgrade

namespace ServerHandoff
open Handoff

-- CONNECT, GET, closing or exhausted, Expect, framed payload, exact
-- authority match, Connection nomination, offered protocol membership.
abbrev Gate := Bool → Bool → Bool → Bool → Bool → Bool → Bool → Bool → Bool

def Refines (gate : Gate) : Prop :=
  ∀ tunnel get closing expect payload matchesHost nominated member,
    gate tunnel get closing expect payload matchesHost nominated member = true ↔
      closing = false ∧ expect = false ∧ payload = false ∧
      (if tunnel then matchesHost = true
       else get = true ∧ nominated = true ∧ member = true)

def member (lines : List (List Upgrade.Item)) : Bool :=
  match Upgrade.run Upgrade.step .noneYet lines.flatten with
  | .onlyMatch | .mixed => true
  | _ => false

theorem membership (lines : List (List Upgrade.Item)) :
    member lines = true ↔ some true ∈ lines.flatten := by
  rw [← Upgrade.request]
  unfold member
  cases Upgrade.run Upgrade.step .noneYet lines.flatten <;> simp [Upgrade.offered]

-- Model a host which cannot publish a channel until its application
-- accepts the request and both response operations have succeeded.
def publish (eligible accepted written flushed : Bool) : Bool :=
  eligible && accepted && written && flushed

def authorized (tunnel get closing expect payload matchesHost nominated : Bool)
    (lines : List (List Upgrade.Item)) (accepted written flushed : Bool) : Prop :=
  closing = false ∧ expect = false ∧ payload = false ∧
    (if tunnel then matchesHost = true
     else get = true ∧ nominated = true ∧ some true ∈ lines.flatten) ∧
    accepted = true ∧ written = true ∧ flushed = true

open scoped Classical in
theorem owner {gate : Gate} (refines : Refines gate)
    (tunnel get closing expect payload matchesHost nominated : Bool)
    (lines : List (List Upgrade.Item)) (accepted written flushed : Bool)
    (fields : List Field) (chunks : List Bytes) (early later : Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ early) :
    Relay.transfer (publish (gate tunnel get closing expect payload matchesHost nominated (member lines))
      accepted written flushed) chunks later =
    (if authorized tunnel get closing expect payload matchesHost nominated lines accepted written flushed
     then some (early ++ later) else none) := by
  unfold Refines at refines
  simp [Relay.transfer, Relay.pumpFlat, wire, boundary, publish, refines, membership, authorized, and_assoc]

#print axioms membership
#print axioms owner
end ServerHandoff
