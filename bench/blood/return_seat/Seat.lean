import Std

namespace Seat

-- Count departures, never arrivals. The table lock protects both samples.
def allow_claim (before current : Nat) (full : Bool) : Bool :=
  decide (before = current ∧ full = true)

-- Assume one increment per vacancy and no wrap. A refill can make full true
-- again, but cannot restore permission based on an older queue observation.
theorem valid (before vacated : Nat) (full : Bool) (fits : before + vacated < 2^64) :
    allow_claim before ((before + vacated) % 2^64) full = true ↔
      full = true ∧ vacated = 0 := by
  rw [Nat.mod_eq_of_lt fits]
  unfold allow_claim
  cases full <;> simp

-- Checking only the final full bit is insufficient even after one refill.
example : allow_claim 7 8 true = false := by decide
example : allow_claim 7 7 false = false := by decide
example : allow_claim 7 7 true = true := by decide

end Seat

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [before, current, full] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected before,current,full")
    unless before < 2^64 && current < 2^64 && full ≤ 1 do
      throw (IO.userError "expected u64 generations and a bit")
    IO.println (if Seat.allow_claim before current (full == 1) then 1 else 0)
