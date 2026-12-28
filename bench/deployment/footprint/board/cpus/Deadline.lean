import Std

namespace BoardDeadline

-- Client observations only. Write returning does not date server receipt.
-- Mirror the first missing event in budget26/paced/run.py.
def bucket (d gate start sent finish : Nat) : Nat :=
  if d < gate then 0
  else if d < start then 1
  else if d < sent then 2
  else if d < finish then 3
  else 4

-- Count each stamp independently, including all ties at the deadline.
def count (d gate start sent finish : Nat) : Nat :=
  (if gate ≤ d then 1 else 0) + (if start ≤ d then 1 else 0) +
  (if sent ≤ d then 1 else 0) + (if finish ≤ d then 1 else 0)

theorem classify (d gate start sent finish : Nat)
    (hg : gate ≤ start) (hs : start ≤ sent) (hf : sent ≤ finish) :
    let k := bucket d gate start sent finish
    k = count d gate start sent finish ∧
    (k < 2 ↔ d < start) ∧ (k < 4 ↔ d < finish) := by
  dsimp only [bucket, count]
  repeat' (split <;> try omega)

end BoardDeadline

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [d, gate, start, sent, finish] := words.mapM String.toNat?
      | throw (IO.userError "expected deadline gate start sent end")
    unless gate ≤ start ∧ start ≤ sent ∧ sent ≤ finish do
      throw (IO.userError "invalid GET clocks")
    IO.println (BoardDeadline.count d gate start sent finish)
