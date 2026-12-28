import Std

-- One linear watch. Its first publication increments zero. Assume no
-- counter wrap, no restart and no missing increment on any publication.
def publish (turn : Nat) : Nat := turn + 1

def advance (turn : Nat) : Nat → Nat
  | 0 => turn
  | n+1 => publish (advance turn n)

theorem count (turn n : Nat) : advance turn n = turn + n := by
  induction n with
  | zero => rfl
  | succ n ih => simp [advance, publish, ih, Nat.add_assoc]

-- Only the next take_up after a without_watch receive is classified.
-- An owner draining a job while already holding the watch has no sample.
def verdict (tag observed : Nat) : Option String :=
  if tag = 0 then none
  else if observed = 0 then some "none"
  else if observed = tag then some "same"
  else if tag < observed then some "newer"
  else none

theorem identity (prior later : Nat) :
    let tag := publish prior
    let observed := advance tag later
    tag ≤ observed ∧ (observed = tag ↔ later = 0) ∧
    verdict tag observed = some (if later = 0 then "same" else "newer") := by
  cases later <;> simp [count, publish, verdict]

theorem absent (prior : Nat) : verdict (publish prior) 0 = some "none" := by
  simp [verdict, publish]

def grade (arg : String) : IO String := do
  let some [tag, observed] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected tag,observed")
  unless tag < 2^64 && observed < 2^64 do
    throw (IO.userError "turn outside u64")
  let some decision := verdict tag observed
    | throw (IO.userError "zero tag or older publication")
  return decision

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing turns")
  let rows ← args.mapM grade
  for row in rows do IO.println row
