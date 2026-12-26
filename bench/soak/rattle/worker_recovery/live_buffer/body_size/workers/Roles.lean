import Std

namespace Roles

-- Each upload is followed by its own echo. One steady socket occupies
-- its worker throughout all three waves. A worker can also be idle.
def assigned (uploads echoes : Nat) (steady : Bool) : Prop :=
  uploads ≤ 3 ∧ (steady = true → uploads = 0) ∧
    echoes = uploads + (if steady then 3 else 0)

def allowed (uploads echoes : Nat) : Bool :=
  decide ((uploads ≤ 3 ∧ echoes = uploads) ∨ (uploads = 0 ∧ echoes = 3))

theorem sound (u e : Nat) (s : Bool) :
    assigned u e s ↔ allowed u e = true ∧ s = decide (e > u) := by
  cases s <;> simp [assigned, allowed] <;> omega

-- Even when both workers handled three echoes, the upload counter
-- distinguishes a steady socket from three successive upload sockets.
example : assigned 0 3 true ∧ assigned 3 3 false := by simp [assigned]

#print axioms sound

end Roles

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [u, e] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected a count pair")
    IO.println (if Roles.allowed u e then (if e > u then "steady" else "other") else "invalid")
