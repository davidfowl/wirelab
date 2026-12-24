import HandoffDecision
import HandoffClauses

namespace HandoffGate
open HandoffDecision

-- Translate every ensures clause. Check that they specify the complete
-- decision for any natural result, including codes other than zero and one.
theorem exact (tunnel : Bool) (status : Nat) (closing nominated : Bool) (summary : Nat)
    (framed : Bool) (result : Nat) :
    handoffSpec tunnel status closing nominated summary framed result ↔
      result = if !closing && (if tunnel then 200 ≤ status && status < 300
        else status == 101 && nominated && summary == 1 && !framed) then 1 else 0 := by
  cases tunnel <;> cases closing <;> cases nominated <;> cases framed <;>
    simp [handoffSpec] <;> (try split) <;> omega

theorem agreement (impl : Bool → Nat → Bool → Bool → Nat → Bool → Nat)
    (verified : ∀ t s c n k f, handoffSpec t s c n k f (impl t s c n k f)) :
    Refines (fun t s c n k f => impl t s c n k f == 1) := by
  intro t s c n k f
  change (impl t s c n k f == 1) = true ↔ _
  rw [(exact ..).mp (verified t s c n k f)]
  cases t <;> simp [and_assoc]

#print axioms exact
#print axioms agreement
end HandoffGate
