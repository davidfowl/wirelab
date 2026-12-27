import Std

namespace Repeated

-- A strict median win in an odd batch means a majority beats the
-- common threshold for that clock. Two majorities need barely overlap.
theorem overlap (k both replyOnly lastOnly neither : Nat)
    (size : both + replyOnly + lastOnly + neither = 2 * k + 1)
    (reply : k < both + replyOnly) (last : k < both + lastOnly) : 1 ≤ both := by
  omega

example : 1 + 12 + 12 + 0 = 25 ∧ 12 < 1 + 12 ∧ 1 < 13 := by decide

def lower (x a b : Nat) : Bool :=
  decide (x + (max a b - min a b) < min a b)

-- Relate the two separate comparisons to one event per cycle. No
-- assumption of statistical independence or cross-process clock sync.
def count (ra rb la lb : Nat) (pairs : List (Nat × Nat)) : Nat :=
  (pairs.filter (fun (r, l) => lower r ra rb && lower l la lb)).length

theorem bothThresholds (r l ra rb la lb : Nat) :
    (lower r ra rb && lower l la lb) = true ↔
    r + (max ra rb - min ra rb) < min ra rb ∧
    l + (max la lb - min la lb) < min la lb := by
  simp [lower]

end Repeated

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some (ra :: rb :: la :: lb :: values) :=
      (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected two pairs of control medians and paired samples")
    if values.length != 50 then throw (IO.userError "expected 25 cycles")
    let mut pairs := #[]
    for i in [:25] do
      pairs := pairs.push (values[2*i]!, values[2*i+1]!)
    IO.println (Repeated.count ra rb la lb pairs.toList)
