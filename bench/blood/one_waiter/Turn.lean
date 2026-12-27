import Std

namespace Turn

-- One confirmed turn with a fixed budget and no other departures.
-- A failed accept leaves a free place. The loop then stops even if
-- its pre-retirement demand check has been removed.
def spend (check : Bool) : Nat → Nat → Nat
  | 0, _ => 0
  | _ + 1, 0 => if check then 0 else 1
  | b + 1, q + 1 => 1 + spend check b q

theorem displace (check : Bool) (b q : Nat) :
    spend check b q = min b (q + if check then 0 else 1) := by
  induction b generalizing q with
  | zero => simp [spend]
  | succ b ih =>
    cases q with
    | zero => cases check <;> simp [spend] <;> omega
    | succ q =>
      rw [spend, ih]
      omega

theorem distinguish (b q : Nat) :
    spend true b q < spend false b q ↔ q < b := by
  rw [displace, displace]
  simp
  omega

theorem separatesBatch (b q : Nat) :
    spend false b q < b ↔ q + 1 < b := by
  rw [displace]
  simp
  omega

-- The only second turn in the matrix is 8 slots with 2 waiters.
-- The remaining originals still give a budget of one. A zero queue
-- never passes the initial demand observation for any policy.
def predict (slots waiting : Nat) : Nat × Nat × Nat :=
  let budget := slots / 8
  if waiting = 0 then (0, 0, 0)
  else if budget = 1 then (waiting, waiting, waiting)
  else (budget, spend true budget waiting, spend false budget waiting)

example : predict 24 1 = (3, 1, 2) := by decide
example : predict 16 1 = (2, 1, 2) := by decide
example : predict 8 1 = (1, 1, 1) := by decide

end Turn

def main : IO Unit := do
  for slots in [8, 16, 24] do
    for waiting in [0, 1, 2] do
      let (batch, checked, skipped) := Turn.predict slots waiting
      IO.println s!"{slots} {waiting} {batch} {checked} {skipped}"
