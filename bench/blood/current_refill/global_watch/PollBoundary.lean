import Std

-- Monotonic ns. The two poll marks include any intervening scheduling.
-- Transmission need not lie within that bracket.
def valid (lo hi begin finish called : Nat) : Bool :=
  decide (lo ≤ hi ∧ hi ≤ finish ∧ finish ≤ called ∧ begin ≤ finish)

theorem partition (lo hi begin finish called tx : Nat)
    (h : valid lo hi begin finish called = true) (actual : lo ≤ tx ∧ tx ≤ hi) :
    finish - hi ≤ finish - tx ∧ finish - tx ≤ finish - lo ∧
    called - tx = (finish - tx) + (called - finish) ∧
    (finish - hi) + (called - finish) ≤ called - tx ∧
    called - tx ≤ (finish - lo) + (called - finish) := by
  simp only [valid, decide_eq_true_eq] at h
  omega

-- Preserve pre-poll time instead of attributing it to Poll.wait.
-- Even the overlapping portion does not identify a cause.
theorem overlap (lo hi begin finish called tx : Nat)
    (h : valid lo hi begin finish called = true) (actual : lo ≤ tx ∧ tx ≤ hi) :
    (tx < begin → finish - tx = (begin - tx) + (finish - begin) ∧
      finish - begin < finish - tx) ∧
    (begin ≤ tx → finish - tx ≤ finish - begin) := by
  simp only [valid, decide_eq_true_eq] at h
  omega

def grade (line : String) : IO String := do
  let fields := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
  let some [lo, hi, begin, finish, called] := fields.mapM String.toNat?
    | throw (IO.userError "expected five natural nanosecond fields")
  unless valid lo hi begin finish called do
    throw (IO.userError "inconsistent poll boundary")
  return s!"{finish - hi} {finish - lo} {called - finish}"

def main : IO Unit := do
  let input ← IO.getStdin
  let mut rows := #[]
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    rows := rows.push (← grade line)
  unless rows.size == 8 * 39 do throw (IO.userError "expected 312 rounds")
  for row in rows do IO.println row
