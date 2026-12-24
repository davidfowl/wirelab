import Duplex
import ClientReuse

namespace UploadPolicy

-- Local policy for an ordinary buffered exchange. The caller has validated
-- the status and excluded a protocol switch. RFC 9112 §9.5 motivates
-- monitoring. Stopping for both entire error classes is our own choice.
abbrev Stop := Nat → Bool → Bool

def Refines (stop : Stop) : Prop :=
  ∀ status writing, 100 ≤ status → status ≤ 599 →
    (stop status writing = true ↔
      writing = true ∧ (status / 100 = 4 ∨ status / 100 = 5))

-- The model's only refusal is 413. A correct classifier never stops on
-- a hint or on 200. The action relation separately enforces the stop.
theorem observe {stop : Stop} (ok : Refines stop) {n w : Nat} {s : Duplex.State}
    (valid : Duplex.valid n w s) (seen : 0 < s.seen) :
    stop s.seen true = true ↔ s.seen = 413 := by
  unfold Duplex.valid at valid
  rw [ok s.seen true (by omega) (by omega)]
  simp
  omega

theorem noFurtherWrites {stop : Stop} (ok : Refines stop) {n w : Nat} {s t : Duplex.State}
    (valid : Duplex.valid n w s) (seen : 0 < s.seen)
    (stopping : stop s.seen true = true) (next : Duplex.step n w s t) :
    t.sent = s.sent ∧ t.seen = 413 :=
  Duplex.noMoreWrites valid ((observe ok valid seen).mp stopping) next

-- Classify only after the reader has framed the response and joined the
-- writer. An aborted write can still deliver a complete error, once.
def outcome (complete sent close stopped : Bool) : Outstanding.Event :=
  if !complete || (!sent && !stopped) then .fault
  else if close || stopped then .peerClose
  else .final

theorem reuse (complete sent close stopped : Bool) :
    ClientReuse.CanSend "POST" [outcome complete sent close stopped] ↔
      complete = true ∧ sent = true ∧ close = false ∧ stopped = false := by
  rw [ClientReuse.exactly]
  cases complete <;> cases sent <;> cases close <;> cases stopped <;>
    simp [outcome, ClientReuse.Allowed]

theorem delivery (complete sent close stopped : Bool) :
    (Outstanding.run ["POST"] [outcome complete sent close stopped]).delivered = ["POST"] ↔
      complete = true ∧ (sent = true ∨ stopped = true) := by
  cases complete <;> cases sent <;> cases close <;> cases stopped <;>
    simp [outcome, Outstanding.run]

#print axioms observe
#print axioms noFurtherWrites
#print axioms reuse
#print axioms delivery
end UploadPolicy
