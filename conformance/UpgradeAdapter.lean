import UpgradeFields

namespace UpgradeCandidate
open Upgrade UpgradeFields

-- Replace this function with a model of your per-field reader. This
-- example validates a whole line and charges its empty slots in a batch.
def read : Reader := fun want s line => do
  let xs ← (parts 44 line).mapM (classify want)
  if xs.count none > s.2 then none else
    some (run step s.1 xs, s.2 - xs.count none)

theorem refines : Refines read := by
  intro want s line
  rcases s with ⟨q, n⟩
  rw [accumulate]
  unfold read
  cases (parts 44 line).mapM (classify want) with
  | none => rfl
  | some xs =>
    by_cases h : xs.count none ≤ n
    · simp [charged, h, Nat.not_lt_of_ge h]
    · simp [charged, h, Nat.lt_of_not_ge h]

end UpgradeCandidate
