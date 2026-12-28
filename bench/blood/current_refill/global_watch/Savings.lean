import Std

-- To exclude a given saving, compare in scaled nanoseconds.
-- Each client has its own attempt and sum of recoverable intervals.
theorem tooLate (attempt deadline saved tail sum limit : Int)
    (cap : 1000 * saved ≤ limit * sum)
    (needed : limit * sum ≤ 1000 * (attempt - deadline))
    (rest : 0 ≤ tail) : deadline ≤ attempt - saved + tail := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length == 8 do throw (IO.userError "expected eight paths")
  for arg in args do
    let some [attempt, sum, limit] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected time and limit")
    unless 0 ≤ limit && limit ≤ 1000 && 0 ≤ sum &&
        limit * sum ≤ 1000 * (attempt - 1000000000) do
      throw (IO.userError "excluded saving could be sufficient")
