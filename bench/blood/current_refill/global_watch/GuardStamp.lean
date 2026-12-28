import Std

namespace GuardStamp

def due (seen now : Nat) : Bool :=
  decide (seen ≠ 0 ∧ seen + 1000000 ≤ now)

def claim (seen current : Nat) : Bool := decide (seen ≠ 0 ∧ seen = current)

-- A positive observed stamp means a published watch. The claim
-- linearizes under the same mutex as local publication.
theorem currentDue (seen current sampled taken : Nat)
    (ready : due seen sampled) (success : claim seen current)
    (clock : sampled ≤ taken) : current ≠ 0 ∧ current + 1000000 ≤ taken := by
  simp [due] at ready
  simp [claim] at success
  omega

theorem refreshed (seen current : Nat) (changed : seen ≠ current) :
    claim seen current = false := by simp [claim, changed]

-- A stamp can be reused before the sampling step. It conveys age
-- at clock resolution only, never identity of the publication.
example : due 1 1000001 && claim 1 1 := by decide

end GuardStamp

def main : IO Unit := do
  for seen in [0, 1, 1000001] do
    for current in [0, 1, 1000001, 1000002] do
      for offset in [999999, 1000000, 1000001] do
        let now := seen + offset
        IO.println s!"{seen} {current} {now} {GuardStamp.due seen now} {GuardStamp.claim seen current}"
