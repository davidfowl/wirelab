import Std

-- Demand is unknown when disqualified, without a listener or on a
-- failed observation. Treating unknown as a negative would rearm.
def decision (demand : Option Bool) (noticed : Bool) : Bool × Bool :=
  match demand with
  | none => (false, false)
  | some ready => (ready, !ready && !noticed)

theorem onlyEmpty :
    (decision d n).2 = true ↔ d = some false ∧ n = false := by
  cases d with
  | none => simp [decision]
  | some b => cases b <;> cases n <;> decide

theorem onlyWaiting :
    (decision d n).1 = true ↔ d = some true := by
  cases d with
  | none => simp [decision]
  | some b => cases b <;> simp [decision]

def main : IO Unit := do
  for d in [none, some false, some true] do
    for n in [false, true] do
      let (ready, arm) := decision d n
      IO.println s!"{ready} {arm}"
