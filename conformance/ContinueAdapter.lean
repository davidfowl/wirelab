import ContinueWait

namespace ContinueCandidate

-- Replace this with the decision made after parsing a complete head.
-- 0 waits, 1 starts the body, 2 delivers a final head, 3 fails closed.
def gate (status remaining : Nat) : Nat :=
  if status < 100 ∨ status = 101 ∨ status > 599 then 3
  else if status ≥ 200 then 2
  else if remaining = 0 then 3
  else if status = 100 then 1
  else 0

theorem refines : ContinueWait.Refines gate := by
  intro s n
  unfold gate ContinueWait.decision
  repeat' first | split
  all_goals omega

end ContinueCandidate
