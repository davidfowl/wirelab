-- A conditional lower bound, in KiB. Only unnamed no-huge-page mappings
-- enter the two RSS readings. Fault counts cover the entire process except
-- for the main thread. Extra faults can make the bound less informative.
def remainder (before after faults : Nat) := after - (before + 4 * faults)

theorem outsideFirst (before after faults fromFirst fromElsewhere removed : Nat)
    (pages : fromFirst ≤ 4 * faults)
    (account : after + removed = before + fromFirst + fromElsewhere) :
    remainder before after faults ≤ fromElsewhere := by
  unfold remainder
  omega

-- Zero lower bound does not imply that new readers supplied those pages.
example : remainder 20 24 1 = 0 ∧ 24 + 0 = 20 + 0 + 4 := by decide

-- The conclusion need not hold for larger faults.
example : remainder 20 28 1 > 0 ∧ 28 + 0 = 20 + 8 + 0 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [before, after, faults] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected before,after,faults")
    IO.println (remainder before after faults)
