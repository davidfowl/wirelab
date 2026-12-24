import ClientWindow

namespace ReuseCandidate

-- Replace this decision with your post-framing check. The second input
-- counts bytes already fetched that belong to no outstanding request.
def gate (closing : Bool) (buffered : Nat) : Bool :=
  if closing then false else buffered == 0

theorem refines : ClientWindow.Refines gate := by
  intro closing buffered
  cases closing <;> simp [gate]

end ReuseCandidate
