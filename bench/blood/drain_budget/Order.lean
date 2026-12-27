import Std

namespace Held

-- Bottom first. Carry the displaced identity into the next position.
def insert (item : Nat) : List Nat → List Nat
  | [] => [item]
  | head :: rest => item :: insert head rest

theorem shifts (item : Nat) (due : List Nat) : insert item due = item :: due := by
  induction due generalizing item with
  | nil => rfl
  | cons x xs ih => simp [insert, ih]

theorem popOrder (item : Nat) (due : List Nat) :
    (insert item due).reverse = due.reverse ++ [item] := by
  rw [shifts, List.reverse_cons]

-- Exchanging two inverted completions cannot increase the larger wait.
-- This only compares fixed finish times, with both requests already present.
theorem exchange (a b first last : Nat) (ab : a ≤ b)
    (_ready : b ≤ first) (ends : first ≤ last) :
    max (first - a) (last - b) ≤ max (first - b) (last - a) := by
  omega

-- Slack must be strictly positive. Later verification cannot restore
-- a deadline already missed at the first byte.
theorem late (start lower check window : Nat)
    (receipt : lower ≤ check) (miss : start + window ≤ lower) :
    window ≤ check - start := by
  omega

end Held

def main : IO Unit := do
  let mut stack : List Nat := []
  for slot in [5,3,7,2,6,1,4] do
    stack := Held.insert slot stack
    IO.println (String.intercalate " " (stack.map toString))
