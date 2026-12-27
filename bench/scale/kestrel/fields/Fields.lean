import Std

namespace Fields

-- After name comparison and OWS trimming. Tokens 0, 1, 2, 3
-- mean "value", "two", "Value" and the empty string.
structure Line where
  selected : Bool
  token : Nat

def pick (lines : List Line) : List Nat :=
  (lines.filter (·.selected)).map (·.token)

def push (code token : Nat) : Nat :=
  match code, token with
  | 0, 0 => 1
  | 0, 1 => 2
  | 1, 1 => 3
  | 2, 0 => 4
  | _, _ => 5

def scan (code : Nat) (lines : List Line) : Nat :=
  lines.foldl (fun c f => if f.selected then push c f.token else c) code

theorem ordered (code : Nat) (lines : List Line) :
    scan code lines = (pick lines).foldl push code := by
  induction lines generalizing code with
  | nil => rfl
  | cons f fs ih =>
    cases h : f.selected <;> simp [scan, pick, h] at ih ⊢ <;> apply ih

theorem ignoreOther (a b : List Line) (n : Nat) :
    pick (a ++ ⟨false, n⟩ :: b) = pick (a ++ b) := by
  simp [pick]

example : scan 0 [⟨true, 0⟩, ⟨true, 1⟩] ≠ scan 0 [⟨true, 1⟩, ⟨true, 0⟩] := by decide
-- One body checksum cannot reconstruct the field list.
example : scan 0 [⟨true, 2⟩] = scan 0 [⟨true, 3⟩] := by decide

end Fields

open Fields

def main : IO Unit := do
  for a in [:4] do
    for b in [:4] do
      for c in [:4] do
        let fields : List Line := [⟨true, a⟩, ⟨false, b⟩, ⟨true, c⟩]
        IO.print (scan 0 fields)
  for a in [:4] do
    for b in [:4] do
      IO.print (scan 0 [⟨true, a⟩, ⟨false, b⟩])
  IO.println ""
