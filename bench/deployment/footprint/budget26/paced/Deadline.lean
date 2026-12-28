import Std

namespace Deadline

-- One GET on the driver's monotonic clock, in ns. A stamp at d counts.
-- 'sent' marks Write returning. It tells us nothing about when the
-- server first saw the request. 'finish' includes checking the reply.
def classify (d gate start sent finish : Nat) : Nat :=
  if d < gate then 0
  else if d < start then 1
  else if d < sent then 2
  else if d < finish then 3
  else 4

-- Half-open intervals remain disjoint even when multiple stamps coincide.
theorem partition (d gate start sent finish : Nat)
    (released : gate ≤ start) (written : start ≤ sent) (checked : sent ≤ finish) :
    let k := classify d gate start sent finish
    k < 5 ∧
    (k = 0 ↔ d < gate) ∧
    (k = 1 ↔ gate ≤ d ∧ d < start) ∧
    (k = 2 ↔ start ≤ d ∧ d < sent) ∧
    (k = 3 ↔ sent ≤ d ∧ d < finish) ∧
    (k = 4 ↔ finish ≤ d) := by
  dsimp only [classify]
  repeat' split
  all_goals omega

#guard classify 9 10 11 12 13 == 0
#guard classify 10 10 11 12 13 == 1
#guard classify 11 10 11 12 13 == 2
#guard classify 12 10 11 12 13 == 3
#guard classify 13 10 11 12 13 == 4
#guard classify 10 10 10 10 10 == 4

end Deadline

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [d, gate, start, sent, finish] := words.mapM String.toNat?
      | throw (IO.userError "expected deadline gate start sent finish")
    unless gate ≤ start ∧ start ≤ sent ∧ sent ≤ finish do
      throw (IO.userError "invalid GET clocks")
    IO.println (Deadline.classify d gate start sent finish)
