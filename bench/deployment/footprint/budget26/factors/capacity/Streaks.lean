import Std

namespace Streaks

-- A fixed grid, never rebased on a late release. The previous deadline
-- is this wave's due time. As in Waves.lean, subtraction clips at zero.
theorem inherited (due previousFinish : Nat) :
    0 < previousFinish - due ↔ due < previousFinish := by omega

def count (period due previousFinish : Nat) : List Nat → Nat × Nat
  | [] => (0, 0)
  | finish :: rest =>
    let next := due + period
    let more := count period next finish rest
    if next < finish then
      if due < previousFinish then (more.1, more.2 + 1)
      else (more.1 + 1, more.2)
    else more

-- Independently label each wave by whether it missed its own deadline.
def late (period due : Nat) : List Nat → List Bool
  | [] => []
  | finish :: rest =>
    decide (due + period < finish) :: late period (due + period) rest

-- Pad the labels with a preceding on-time wave at the origin. A false
-- to true transition starts a run. Two adjacent true labels continue it.
theorem partition (period due previousFinish : Nat) (xs : List Nat) :
    let labels := late period due xs
    let edges := (decide (due < previousFinish) :: labels).zip labels
    let result := count period due previousFinish xs
    result.1 = edges.countP (fun pair => !pair.1 && pair.2) ∧
    result.2 = edges.countP (fun pair => pair.1 && pair.2) ∧
    result.1 + result.2 = labels.countP id := by
  induction xs generalizing due previousFinish with
  | nil => simp [count, late]
  | cons finish rest ih =>
    specialize ih (due + period) finish
    by_cases missed : due + period < finish <;> by_cases prior : due < previousFinish <;>
      simp [count, late, List.countP_cons, missed, prior] at ih ⊢ <;> omega

#guard count 10 0 0 [11, 21, 30, 41, 55, 65] == (2, 3)
#guard count 10 0 0 [10, 20, 30] == (0, 0)

end Streaks

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some (period :: first :: rest) := words.mapM String.toNat?
      | throw (IO.userError "expected a period and at least one finish")
    if period == 0 then throw (IO.userError "zero period")
    let mut previous := first
    for finish in rest do
      if finish ≤ previous then throw (IO.userError "non-increasing finishes")
      previous := finish
    let (starts, continued) := Streaks.count period 0 0 (first :: rest)
    IO.println s!"{starts} {continued}"
