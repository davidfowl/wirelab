import Std

namespace StopPrefix

-- At the earlier sample at most 'writers' bytes can precede the stop
-- line. The reader consumes only those writer lines through their LFs.
-- The second sample is immediately before reading the stop line.
theorem survives (earlier writers visible later : Nat)
    (fifo : earlier ≤ writers + visible) (unread : visible ≤ later) :
    earlier - writers ≤ later := by omega

-- With exactly the last byte missing there need be no stop bytes yet.
-- A writer may still be in WriteLine, even after the body reached EOF.
example : 41 - 42 = (0 : Nat) := by decide
example : 43 - 42 = (1 : Nat) := by decide

end StopPrefix

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [earlier, writers, later] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected earlier,writers,later")
    if earlier - writers > later then
      throw (IO.userError "stop bytes disappeared")
    IO.println (earlier - writers)
