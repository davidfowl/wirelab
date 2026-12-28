import Std

-- Inputs have already passed the age and eligibility checks. The pair
-- is (idle timestamp, global slot). Slots are visited in ascending order.
abbrev Seat := Nat × Nat

def before (a b : Seat) : Prop :=
  a.1 < b.1 ∨ (a.1 = b.1 ∧ a.2 ≤ b.2)

def pick (a b : Seat) : Seat :=
  if b.1 < a.1 ∨ (b.1 = a.1 ∧ b.2 < a.2) then b else a

theorem earliest (seats : List Seat) (seed : Seat) :
    let best := seats.foldl pick seed
    best ∈ seed :: seats ∧ ∀ s ∈ seed :: seats, before best s := by
  induction seats generalizing seed with
  | nil => simp [before]
  | cons a rest ih =>
    obtain ⟨found, first⟩ := ih (pick seed a)
    have h := first (pick seed a) (by simp)
    simp only [List.foldl_cons, List.mem_cons] at *
    constructor
    · rcases found with same | tail
      · rw [same]
        unfold pick
        split <;> simp
      · exact Or.inr (Or.inr tail)
    · intro s member
      rcases member with rfl | rfl | tail
      · unfold before at *
        generalize e : pick _ _ = w at *
        unfold pick at e
        split at e <;> subst w <;> omega
      · unfold before at *
        generalize e : pick _ _ = w at *
        unfold pick at e
        split at e <;> subst w <;> omega
      · exact first s (Or.inr tail)

-- In the full-listener test, a client ID is its rank in the observed
-- reply order. For exactly n arrivals, the closed IDs must be 0 .. n-1.
theorem closedRanks (n x : Nat) : x ∈ List.range n ↔ x < n := by simp

def never : Nat := 18446744073709551615

def main (args : List String) : IO Unit := do
  for arg in args do
    let some values := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected natural numbers")
    match values with
    | 0 :: n :: ids => IO.println s!"{ids == List.range n}"
    | 1 :: now :: quiet :: xs =>
      let seats := xs.zipIdx.filter fun x =>
        x.1 != never && x.1 ≤ now && now - x.1 ≥ quiet
      let best := seats.foldl pick (never, never)
      if xs.contains 0 then IO.println "vacant"
      else IO.println s!"{best.1} {best.2} {seats.length}"
    | _ => throw (IO.userError "invalid mode")
