import Std

-- The two elapsed intervals share a boundary. Their upper bounds
-- cannot both be charged to an exchange when the timestamp is uncertain.
theorem combined (write lo receipt hi verified : Nat)
    (a : write ≤ lo) (b : lo ≤ receipt) (c : receipt ≤ hi) (d : hi ≤ verified) :
    verified - write = receipt - write + (verified - receipt) ∧
    lo - write ≤ receipt - write ∧ receipt - write ≤ hi - write ∧
    verified - hi ≤ verified - receipt ∧ verified - receipt ≤ verified - lo := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length = 329 do throw (IO.userError "expected 329 responses")
  for input in args do
    let some [write, lo, hi, verified, sendLow, sendHigh, readLow, readHigh] :=
        (input.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected nonnegative nanoseconds")
    unless write ≤ lo && lo ≤ hi && hi ≤ verified &&
        sendLow + write == lo && sendHigh + write == hi &&
        readLow + hi == verified && readHigh + lo == verified do
      throw (IO.userError "receipt interval")
