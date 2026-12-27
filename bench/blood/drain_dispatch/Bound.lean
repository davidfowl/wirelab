import Std

namespace Dispatch

def cutoff (now original existing : Nat) : Nat :=
  let cap := if existing = 0 then now + 750000000 else existing
  let stop := min original cap
  if stop ≤ now then 0 else stop

theorem live (now original existing : Nat)
    (held : cutoff now original existing ≠ 0) :
    now < cutoff now original existing ∧ cutoff now original existing ≤ original ∧
    (existing = 0 → cutoff now original existing ≤ now + 750000000) ∧
    (existing ≠ 0 → cutoff now original existing ≤ existing) := by
  unfold cutoff at *
  by_cases h : existing = 0 <;> simp [h] at held ⊢ <;> split <;> omega

-- The first hold fixes a ceiling. No later successful join
-- can extend it, regardless of the order of connection deadlines.
inductive Holds (first : Nat) : Nat → Prop where
  | start : cutoff first d 0 ≠ 0 → Holds first (cutoff first d 0)
  | step : Holds first old → cutoff now d old ≠ 0 → Holds first (cutoff now d old)

theorem capped {first endAt} (h : Holds first endAt) :
    endAt ≠ 0 ∧ endAt ≤ first + 750000000 := by
  induction h with
  | start ok => exact ⟨ok, (live _ _ _ ok).2.2.1 rfl⟩
  | step _ ok ih => exact ⟨ok, Nat.le_trans ((live _ _ _ ok).2.2.2 ih.1) ih.2⟩

end Dispatch

def main : IO Unit := do
  for n in [100, 750000099, 750000100] do
    for d in [99, 100, 101, 750000100, 2000000000] do
      for old in [0, 750000100] do
        IO.println s!"{n} {d} {old} {Dispatch.cutoff n d old}"
