import ServerHandoff

namespace ServerCandidate

-- Replace this gate with the decision made after head validation.
def eligible : ServerHandoff.Gate := fun tunnel get closing expect payload authority nominated offered =>
  if closing || expect || payload then false
  else if tunnel then authority
  else get && nominated && offered

theorem refines : ServerHandoff.Refines eligible := by
  intro t g c e p a n o
  cases t <;> cases c <;> cases e <;> cases p <;> simp [eligible, and_assoc]

end ServerCandidate
