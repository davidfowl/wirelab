import BloodHandoff
open BloodHandoff HandoffDecision HandoffNumbers
theorem refines : Refines gate := by
  intro t s c n k f
  cases t <;> cases c <;> simp [gate, first, limit, switch, single, and_assoc]
def ownerAgreement := HandoffDecision.owner (gate := gate) refines
#print axioms refines
#print axioms ownerAgreement

theorem closeAgreement (t : Bool) (s : Nat) (c a : Bool) :
    veto t s c a = ConnectPolicy.veto t s c a := by
  cases t <;> cases c <;> cases a <;> simp [veto, ConnectPolicy.veto, close_first, close_limit]

theorem effective : ConnectPolicy.Matches accepts := by
  intro t s c a n k f
  unfold accepts
  rw [closeAgreement]
  exact ConnectPolicy.policy refines t s c a n k f

def effectiveOwner := ConnectPolicy.switchOwner effective
#print axioms closeAgreement
#print axioms effective
#print axioms effectiveOwner
