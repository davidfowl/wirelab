import Std

-- Reports while absent set one bit. Return consumes the bit and
-- creates at most one more turn. A direct dispatch from a seated
-- socket consumes its own report and is excluded from both counts.
inductive Action where
  | report
  | finish

def turns : Bool → List Action → Nat
  | _, [] => 0
  | _, .report :: xs => turns true xs
  | b, .finish :: xs => b.toNat + turns false xs

def reports : List Action → Nat
  | [] => 0
  | .report :: xs => 1 + reports xs
  | .finish :: xs => reports xs

theorem extra_turns (xs : List Action) (b : Bool) :
    turns b xs ≤ reports xs + b.toNat := by
  induction xs generalizing b with
  | nil => simp [turns]
  | cons a xs ih =>
    have f := ih false
    have t := ih true
    cases a <;> simp [turns, reports] at * <;> omega
