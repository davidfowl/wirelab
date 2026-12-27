import Std

namespace Votes

def count (m : Nat) :=
  m % 2 + m / 2 % 2 + m / 4 % 2 + m / 8 % 2

def share (m : Nat) : Bool := decide (count m ≥ 3)
def push (m : Nat) (heavy : Bool) := m % 8 * 2 + if heavy then 1 else 0

theorem table : ∀ i : Fin 16,
    share i.val = true ↔ i.val ∈ [7, 11, 13, 14, 15] := by decide

-- A single long batch cannot enable sharing from empty history.
theorem one (heavy : Bool) : share (push 0 heavy) = false := by
  cases heavy <;> decide

-- Two light observations suffice to stop sharing regardless of earlier cost.
theorem recover (m : Nat) : share (push (push m false) false) = false := by
  simp [share, count, push]
  omega

theorem heavy (m : Nat) : share (push (push (push m true) true) true) = true := by
  simp [share, count, push]
  omega

theorem cutoff (ticks served limit : Nat) (positive : served > 0) :
    ticks / served > limit ↔ (limit + 1) * served ≤ ticks :=
  Nat.le_div_iff_mul_le positive

end Votes

-- Even at 128 items, costing a batch one tick shy of the first heavy
-- quotient counts as light. Zero served items leave history unchanged.
def main : IO Unit := do
  for m in List.range 16 do
    let light := Votes.push m false
    let slow := Votes.push m true
    let cases := [light, light, light, slow, slow]
    let values := [m, if Votes.share m then 1 else 0, m] ++ cases ++ cases ++ cases
    IO.println (String.intercalate " " (values.map toString))
