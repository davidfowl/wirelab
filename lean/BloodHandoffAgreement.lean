import BloodHandoff
open BloodHandoff HandoffDecision HandoffNumbers
theorem refines : Refines gate := by
  intro t s c n k f
  cases t <;> cases c <;> simp [gate, first, limit, switch, single, and_assoc]
def ownerAgreement := HandoffDecision.owner (gate := gate) refines
#print axioms refines
#print axioms ownerAgreement
