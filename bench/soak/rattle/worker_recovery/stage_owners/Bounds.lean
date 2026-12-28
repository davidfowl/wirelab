import Std

-- The diagnostic enters the outer interval before reserve and the inner
-- interval after it. It leaves the inner interval before drop, outer after.
-- Assumptions concern simultaneous counts, not allocated or resident bytes.
namespace StageOwners

theorem bounded (firstLow firstActual laterActual laterHigh : Nat)
    (initial : firstLow ≤ firstActual) (later : laterActual ≤ laterHigh)
    (observed : laterHigh ≤ firstLow) : laterActual ≤ firstActual := by
  omega

theorem more (firstHigh firstActual laterActual laterLow : Nat)
    (initial : firstActual ≤ firstHigh) (later : laterLow ≤ laterActual)
    (observed : firstHigh < laterLow) : firstActual < laterActual := by
  omega

-- When neither test fires, both outcomes are consistent with the data.
theorem ambiguity (a b c d : Nat) (first : a ≤ b) (later : c ≤ d)
    (openRight : ¬ d ≤ a) (openLeft : ¬ b < c) :
    (∃ x y, a ≤ x ∧ x ≤ b ∧ c ≤ y ∧ y ≤ d ∧ x < y) ∧
    (∃ x y, a ≤ x ∧ x ≤ b ∧ c ≤ y ∧ y ≤ d ∧ y ≤ x) := by
  exact ⟨⟨a, d, by omega⟩, ⟨b, c, by omega⟩⟩

end StageOwners

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a,b,c,i,j,k,l] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected three RSS readings and two peak intervals")
    unless 0 < a && 0 < b && 0 < c && i ≤ j && k ≤ l && j ≤ 8 && l ≤ 8 do
      throw (IO.userError "invalid reading")
    let status := if l ≤ i then "no increase" else if j < k then "increase" else "unknown"
    IO.println s!"{decide (10 * max b c > 11 * a)} {status}"
