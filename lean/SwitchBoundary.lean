import SwitchIL
import Handoff

namespace SwitchBoundary
open Handoff

def reads (q : Phase) : List Bytes → Phase × Bytes
  | [] => (q, [])
  | x :: xs =>
    let a := feed q x
    let b := reads a.1 xs
    (b.1, a.2 ++ b.2)

theorem flatten (q : Phase) (chunks : List Bytes) :
    reads q chunks = feed q chunks.flatten := by
  induction chunks generalizing q with
  | nil => rfl
  | cons x xs ih => simp only [reads,ih,List.flatten_cons,segmentation]

-- Some [] is an authorized empty stream. None gives no access at all.
def publish (tunnel option : Bool) (state : Nat) (chunks : List Bytes) : Option Bytes :=
  let r := reads .start chunks
  if r.1 = .detached ∧ SwitchIL.execute tunnel 101 state option = some true
  then some r.2 else none

theorem exactOwner (fields : List Field) (payload : Bytes) (chunks : List Bytes)
    (wire : chunks.flatten = fieldBlock fields ++ payload)
    (lines : List (List Upgrade.Item)) (tunnel option : Bool) (state : Nat)
    (stored : UpgradeIL.scan 0 lines.flatten = some state) :
    publish tunnel option state chunks =
      if tunnel = false ∧ option = true ∧ Upgrade.values lines.flatten = [true]
      then some payload else none := by
  unfold publish
  rw [flatten,wire,boundary]
  simp only [SwitchIL.selection lines tunnel option 101 state stored, true_and]
  simp [and_assoc,and_comm,and_left_comm]

theorem incomplete (chunks : List Bytes) (wire : chunks.flatten = [13])
    (tunnel option : Bool) (state : Nat) :
    publish tunnel option state chunks = none := by
  unfold publish
  rw [flatten,wire]
  simp [feed,step]

#print axioms flatten
#print axioms exactOwner
#print axioms incomplete
end SwitchBoundary
