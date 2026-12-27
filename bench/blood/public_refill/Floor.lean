import Std

-- Nanoseconds, in the server's monotonic clock domain. Each completed
-- refill must precede the next accept by at least one full interval.
namespace Refill

abbrev Steps := List (Nat × Nat)

def valid (due last : Nat) : Steps → Bool
  | [] => decide (due ≤ last)
  | (a, f) :: rest =>
    decide (due ≤ a ∧ a + 35000000 ≤ f) && valid (f + 100000000) last rest

def held (xs : Steps) : Nat := (xs.map fun (a, f) => f - a).sum

theorem lower (xs : Steps) (due last : Nat) (h : valid due last xs = true) :
    xs.length * 35000000 ≤ held xs ∧
    due + xs.length * 100000000 + held xs ≤ last := by
  induction xs generalizing due with
  | nil => simp [valid] at h; simpa [held] using h
  | cons x xs ih =>
    rcases x with ⟨a, f⟩
    simp only [valid, Bool.and_eq_true, decide_eq_true_eq] at h
    have rest := ih _ h.2
    have eq : held ((a,f) :: xs) = (f - a) + held xs := by simp [held]
    rw [eq, List.length_cons]
    omega

theorem eighth (xs : Steps) (notice last : Nat) (n : xs.length = 7)
    (h : valid (notice + 50000000) last xs = true) :
    notice + 995000000 ≤ notice + 750000000 + held xs ∧
    notice + 750000000 + held xs ≤ last := by
  have bound := lower _ _ _ h
  rw [n] at bound
  omega

def steps : List Nat → Steps
  | a :: f :: xs => (a, f) :: steps xs
  | _ => []

end Refill

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some (n :: last :: times) := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected clock samples")
    let xs := Refill.steps times
    unless times.length == 14 && Refill.valid (n + 50000000) last xs do
      throw (IO.userError "expected seven delayed refills before eighth accept")
    IO.println s!"{n + 995000000} {n + 750000000 + Refill.held xs}"
