import Std

namespace Admission

-- One process CPU clock throughout, in ns. Equal readings are legal.
-- The samples partition CPU charges, not wall time or causes of work.
def ordered (a : Nat) : List Nat → Bool
  | [] => true
  | b :: rest => a ≤ b && ordered b rest

def charges (a : Nat) : List Nat → List Nat
  | [] => []
  | b :: rest => (b - a) :: charges b rest

theorem subdivide {a b c : Nat} (ab : a ≤ b) (bc : b ≤ c) :
    c - a = (b - a) + (c - b) := by omega

theorem telescope (a : Nat) (rest : List Nat) (h : ordered a rest) :
    a ≤ rest.getLastD a ∧ rest.getLastD a - a = (charges a rest).sum := by
  induction rest generalizing a with
  | nil => simp [charges]
  | cons b rest ih =>
    simp [ordered] at h
    obtain ⟨bc, sum⟩ := ih b h.2
    rw [List.getLastD_cons, charges, List.sum_cons, ← sum]
    exact ⟨Nat.le_trans h.1 bc, subdivide h.1 bc⟩

-- Any two samplings of the same window account for the same total.
theorem refineWindow (a : Nat) (xs ys : List Nat)
    (hx : ordered a xs) (hy : ordered a ys) (same : xs.getLastD a = ys.getLastD a) :
    (charges a xs).sum = (charges a ys).sum := by
  rw [← (telescope a xs hx).2, ← (telescope a ys hy).2, same]

#guard ordered 7 [7, 9, 9] && charges 7 [7, 9, 9] == [0, 2, 0]

end Admission

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some (a :: rest) := words.mapM String.toNat?
      | throw (IO.userError "expected natural CPU stamps")
    unless (rest.length == 1 || rest.length == 5) && Admission.ordered a rest do
      throw (IO.userError "expected two or six nondecreasing CPU stamps")
    let values := (rest.getLastD a - a) :: Admission.charges a rest
    IO.println (String.intercalate " " (values.map toString))
