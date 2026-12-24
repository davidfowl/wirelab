import UpgradeMember

namespace UpgradeCandidate
open Upgrade UpgradeFields

-- Replace this function with a model of your per-field reader. This
-- example splits at the first slash, validates both spans and charges
-- a whole line in a batch. Change the predicate to model a library.
def classifySpan := UpgradeMember.member (fun b => decide (FieldWire.tchar b)) true true

def read : Reader := fun want s line => do
  let xs ← (parts 44 line).mapM (classifySpan want)
  if xs.count none > s.2 then none else
    some (run step s.1 xs, s.2 - xs.count none)

theorem refines : Refines read := by
  intro want s line
  rcases s with ⟨q, n⟩
  rw [accumulate]
  unfold read classifySpan
  rw [UpgradeMember.exact _ (fun _ => rfl)]
  cases (parts 44 line).mapM (classify want) with
  | none => rfl
  | some xs =>
    by_cases h : xs.count none ≤ n
    · simp [charged, h, Nat.not_lt_of_ge h]
    · simp [charged, h, Nat.lt_of_not_ge h]

end UpgradeCandidate
