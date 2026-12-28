import Std

namespace NaturalVacancy

-- A detached guest keeps its nonzero ownership marker. Only a
-- published zero is vacant. The scan never resets a negative result.
def full (xs : List Nat) : Bool := xs.all (· != 0)

def scan (a b c d : List Nat) : Bool := full a && full b && full c && full d

theorem occupied (xs : List Nat) : full xs = true ↔ 0 ∉ xs := by
  simp [full, List.all_eq_true]
  constructor
  · exact fun h hz => h 0 hz rfl
  · intro h x hx eq
    exact h (eq ▸ hx)

theorem together (a b c d : List Nat) :
    scan a b c d = true ↔ 0 ∉ a ++ b ++ c ++ d := by
  simp [scan, occupied, not_or, and_assoc]

inductive Decision where
  | dispatch | restore | retire
  deriving DecidableEq

def finish (ready : Bool) (a b c d : List Nat) : Decision :=
  if ready then .dispatch else if scan a b c d then .retire else .restore

theorem possible (ready : Bool) (a b c d : List Nat) :
    finish ready a b c d = .retire ↔ ready = false ∧ 0 ∉ a ++ b ++ c ++ d := by
  rw [← together]
  cases ready <;> cases h : scan a b c d <;> simp [finish, h]

theorem returnFirst (a b c d : List Nat) :
    finish true a b c d = .dispatch := by rfl

theorem spare (a b c d : List Nat) (hole : 0 ∈ a ++ b ++ c ++ d) :
    finish false a b c d = .restore := by
  have h : scan a b c d ≠ true := fun ok => (together a b c d).mp ok hole
  simp [finish, h]

end NaturalVacancy

def main : IO Unit := do
  for n in [1, 2, 4] do
    for position in [:2*n+1] do
      let seats := (List.range (2*n)).map fun i => if i == position then 0 else i+1
      IO.println s!"{n} {position} {NaturalVacancy.full seats}"

namespace NaturalVacancy

-- Only a proposed retirement needs the second sample.
def recheck (first second : Bool) (a b c d : List Nat) : Decision :=
  match finish first a b c d with
  | .retire => if second then .dispatch else .retire
  | other => other

theorem quietOnly (first second : Bool) (a b c d : List Nat) :
    recheck first second a b c d = .retire ↔
    first = false ∧ second = false ∧ 0 ∉ a ++ b ++ c ++ d := by
  rw [← together]
  cases first <;> cases second <;> cases h : scan a b c d <;> simp [recheck, finish, h]

theorem seenLate (a b c d : List Nat) (held : scan a b c d = true) :
    recheck false true a b c d = .dispatch := by
  simp [recheck, finish, held]

end NaturalVacancy
