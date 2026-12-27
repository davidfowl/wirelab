import Std

-- One skipped part of a 100 ms fallback interval. A notification can
-- arrive after the timer, in which case the lead is zero.
def lead (due notice : Nat) := due - notice

theorem fallback (period : due = scan + 2 * grace) (observed : scan ≤ hint)
    (inspected : hint ≤ notice) (confirmed : notice + grace ≤ turn) :
    lead due notice ≤ 2 * grace ∧ hint + grace ≤ turn ∧
    due + grace ≤ turn + lead due notice := by
  unfold lead
  omega

-- A wake is only armed on a later empty scan, after a previous
-- successful turn's cooldown. It still cannot advance a refill
-- inside the minimum interval after its predecessor.
theorem separated (cooldown : previous + grace ≤ scan) (armed : scan ≤ hint)
    (inspected : hint ≤ notice) (confirmed : notice + grace ≤ turn) :
    previous + 2 * grace ≤ turn := by omega

example : lead 100 101 = 0 := by decide

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [scan, due, hint, notice, turn] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected five timestamps")
    let grace := 50000000
    unless due = scan + 2 * grace ∧ scan ≤ hint ∧ hint ≤ notice ∧ notice + grace ≤ turn do
      throw (IO.userError "invalid advance or early turn")
    IO.println s!"{lead due notice} {turn - notice - grace}"
