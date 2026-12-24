import StreamLength

-- Minimal worked adapter. Replace this transition with the semantics of
-- the operation extracted from your implementation and justify the mapping.
namespace Candidate
def step : StreamLength.Debit := fun left n =>
  if left < n then none else some (left - n)

theorem refines : StreamLength.Refines step := by
  intro left n
  simp only [step]
  split <;> split <;> first | rfl | omega
end Candidate
