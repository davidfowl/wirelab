import Std

-- One retirement, before any local refills. Equality is a comparison
-- of sampled values. It cannot establish the identity of a guest.
def same (m₁ d₁ m₂ d₂ : Nat) : Bool := m₁ == m₂ && d₁ == d₂

theorem unchanged (m₁ d₁ m₂ d₂ m₃ d₃ : Nat)
    (confirm : same m₁ d₁ m₂ d₂) (commit : same m₂ d₂ m₃ d₃) :
    m₁ = m₃ ∧ d₁ = d₃ := by
  simp [same] at *
  omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [m,d,x,y] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected notice and second observation")
    IO.println s!"{same m d x y}"
