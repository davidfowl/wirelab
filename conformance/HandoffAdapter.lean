import HandoffDecision

namespace HandoffCandidate

-- Replace with your decision after validating a single-layer offer and head.
def gate : HandoffDecision.Gate := fun tunnel status closing nominated summary framed =>
  if closing then false
  else if tunnel then 200 ≤ status && status < 300
  else status == 101 && nominated && summary == 1 && !framed

theorem refines : HandoffDecision.Refines gate := by
  intro tunnel status closing nominated summary framed
  cases closing <;> cases tunnel <;> simp [gate, and_assoc]

end HandoffCandidate
