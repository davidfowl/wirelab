import ServerHandoff
import BloodServerGraph

namespace BloodServerAgreement
open BloodServerIR ServerHandoff

-- Success is part of the theorem. An unsupported instruction or an
-- uninitialized read cannot accidentally pass as a refusal.
set_option maxHeartbeats 6000000 in
theorem complete (t g c e p a n o : Bool) :
    execute serverCode t g c e p a n o =
      some (!c && !e && !p && (if t then a else g && n && o)) := by
  cases t <;> cases g <;> cases c <;> cases e <;> cases p <;>
    cases a <;> cases n <;> cases o <;> decide

def gate : Gate := fun t g c e p a n o => (execute serverCode t g c e p a n o).getD false

theorem agreement : Refines gate := by
  intro t g c e p a n o
  cases t <;> simp [gate, complete, and_assoc]

def owner := ServerHandoff.owner (gate := gate) agreement

#print axioms complete
#print axioms agreement
#print axioms owner
end BloodServerAgreement
