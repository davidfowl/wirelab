import Handoff
namespace Relay
open Handoff

-- Input is the field block after parsing the status line.
def pump (q : Phase) : List Bytes → Phase × Bytes
  | [] => (q,[])
  | b :: bs =>
    let first := feed q b
    let rest := pump first.1 bs
    (rest.1,first.2 ++ rest.2)

theorem pumpFlat (q : Phase) (parts : List Bytes) :
    pump q parts = feed q parts.flatten := by
  induction parts generalizing q with
  | nil => rfl
  | cons b bs ih => simp only [pump,ih,List.flatten_cons,segmentation]

theorem noEarly (fs : List Field) (a b : Bytes) (h : a ++ b = fieldBlock fs)
    (more : b ≠ []) : (feed .start a).1 ≠ .detached := by
  have full := headOnly fs
  rw [← h,segmentation] at full
  intro early
  simp [early,detachedBytes,more] at full

-- The proxy has already drained the upstream head and may have read
-- beyond it. Its local handshake has an independent set of fields.
def transfer (allowed : Bool) (up : List Bytes) (later : Bytes) : Option Bytes :=
  let r := pump .start up
  if allowed && r.1 == .detached then some (r.2 ++ later) else none

def relay (a b : Bool) (up : List Bytes) (later : Bytes) (gs : List Field)
    (deliver : Bytes → List Bytes) : Option Bytes :=
  (transfer a up later).bind fun buffered =>
    transfer b (deliver (fieldBlock gs ++ buffered)) []

theorem twoHops (fs gs : List Field) (up : List Bytes) (early later : Bytes)
    (a b : Bool) (hu : up.flatten = fieldBlock fs ++ early)
    (deliver : Bytes → List Bytes) (hd : ∀ xs, (deliver xs).flatten = xs) :
    relay a b up later gs deliver =
      if a && b then some (early ++ later) else none := by
  cases a <;> cases b <;> simp [relay,transfer,pumpFlat,hu,hd,boundary]

end Relay
#print axioms Relay.noEarly
#print axioms Relay.twoHops
