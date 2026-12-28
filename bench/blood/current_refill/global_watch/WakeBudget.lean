import Std

-- Neither the running CPU counter nor the runqueue delta is a
-- disjoint part of the measured restoration interval.
theorem leftover (attempt lead wake restore wrapper before worker after other : Int)
    (path : attempt + lead =
      39 * 30000000 + wake + restore + wrapper + before + worker + after + other) :
    attempt - restore + lead = 39 * 30000000 + wake + wrapper + before + worker + after + other := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length = 8 do throw (IO.userError "expected eight incumbents")
  for input in args do
    let some [attempt, wake, restore, wrapper, cpu, queued, before, worker, after,
              other, lead, noWake, noRestore, noWorker] := (input.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected client and server durations")
    unless [wake,restore,wrapper,cpu,queued,before,worker,after,other].all (· ≥ 0)
        && cpu ≤ restore
        && attempt + lead == 39 * 30000000 + wake + restore + wrapper + before + worker + after + other
        && noWake + wake == attempt && noRestore + restore == attempt && noWorker + worker == attempt do
      throw (IO.userError "time partition")
