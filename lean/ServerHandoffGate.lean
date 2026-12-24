import ServerHandoff
import ServerHandoffClauses

namespace ServerHandoffGate
open ServerHandoff

-- The actual translated postconditions must determine a unique result.
-- Quantifying over Nat also excludes unrecognized return codes.
theorem exact (t g c e p a n o : Bool) (result : Nat) :
    serverHandoffSpec t g c e p a n o result ↔
      result = if !c && !e && !p && (if t then a else g && n && o) then 1 else 0 := by
  cases t <;> cases c <;> cases e <;> cases p <;>
    simp [serverHandoffSpec] <;> cases a <;> cases g <;> cases n <;> cases o <;> simp

theorem agreement (impl : Bool → Bool → Bool → Bool → Bool → Bool → Bool → Bool → Nat)
    (verified : ∀ t g c e p a n o, serverHandoffSpec t g c e p a n o (impl t g c e p a n o)) :
    Refines (fun t g c e p a n o => impl t g c e p a n o == 1) := by
  intro t g c e p a n o
  change (impl t g c e p a n o == 1) = true ↔ _
  rw [(exact ..).mp (verified t g c e p a n o)]
  cases t <;> simp [and_assoc]

#print axioms exact
#print axioms agreement
end ServerHandoffGate
