import Std

-- Fixed-count watch/replay.py check_cost. Stdin rows are whitespace
-- separated A B R C F L N E. Move F to the left to preserve Python's
-- signed subtraction. Balance is independent of the no-loss verdict.
structure Counts where
  admissions : Nat
  replies : Nat
  reconnects : Nat
  announced : Nat
  last : Nat
  lost : Nat
  fresh : Nat
  noticed : Nat

def balanced (c : Counts) : Bool :=
  decide (c.admissions + c.replies = 2048 ∧
          c.admissions + c.fresh = 16 + c.reconnects ∧
          c.reconnects + c.last = c.announced + c.lost + c.fresh + c.noticed)

theorem cancelFresh (c : Counts) (h : balanced c = true) :
    c.admissions + c.last = 16 + c.announced + c.lost + c.noticed := by
  simp only [balanced, decide_eq_true_eq] at h
  omega

-- A failed fresh connection and its extra reconnect leave both
-- identities and the number of successful responses unchanged.
def extraLoss (c : Counts) : Counts :=
  {c with reconnects := c.reconnects + 1, fresh := c.fresh + 1}

theorem unchanged (c : Counts) :
    balanced (extraLoss c) = true ↔ balanced c = true := by
  simp only [balanced, extraLoss, decide_eq_true_eq]
  omega

-- Print the common aggregate A + F per valid row, only after every
-- row passes. The caller must still check all loss and EOF counters.
def main : IO Unit := do
  let input ← IO.getStdin
  let mut results := #[]
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let fields := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [a,b,r,c,f,l,n,e] := fields.mapM String.toNat?
      | throw (IO.userError "expected eight natural counts")
    unless balanced ⟨a,b,r,c,f,l,n,e⟩ do
      throw (IO.userError "unbalanced reuse counts")
    results := results.push (a + f)
  if results.isEmpty then throw (IO.userError "missing reuse counts")
  for result in results do IO.println result
