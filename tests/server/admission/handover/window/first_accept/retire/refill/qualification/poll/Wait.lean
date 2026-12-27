import Std

-- No wrap. One finite deadline has already been selected. An event can
-- wake either poll earlier and a scheduler can resume it later.
def remaining (due sample : Nat) := due - sample

theorem expired (h : due ≤ sample) : remaining due sample = 0 := by
  unfold remaining
  omega

theorem saved (h : scan ≤ sample) :
    remaining due scan = remaining due sample + min (sample - scan) (due - scan) := by
  unfold remaining
  omega

-- Work after sampling still adds delay, even with the refresh.
theorem requestedEnd (h : sample ≤ entered) :
    entered + remaining due sample =
    max entered (due + (entered - sample)) := by
  unfold remaining
  omega

-- Eight positive scans, seven further 50 ms waits between turns.
-- Conditional arithmetic only. Assume no early wake or other delays.
def series (sample : Nat) := 8 * (35 + remaining 50 sample) + 7 * 50
example : series 0 = 1030 ∧ series 35 = 750 := by decide

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [scan, sample, due, delay, entered] :=
      (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected five timestamps")
    unless scan ≤ sample ∧ sample ≤ entered ∧ delay = remaining due sample do
      throw (IO.userError "wrong relative wait")
    IO.println s!"{min (sample - scan) (due - scan)} {entered + delay}"
