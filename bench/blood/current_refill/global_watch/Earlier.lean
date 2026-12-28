import Std

-- For any owner, an upper bound on recoverable time also bounds
-- the earliest possible waiter verification on that fixed schedule.
theorem stillLate (attempt cap saved tail deadline : Int)
    (limit : deadline ≤ attempt - cap)
    (within : saved ≤ cap) (later : 0 ≤ tail) :
    deadline ≤ attempt - saved + tail := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length = 8 * 39 do throw (IO.userError "expected 39 waves of eight owners")
  for raw in args do
    let some [elapsed, lead, over, rest, send, reply, longest, noExchange,
              noOverrun, noLongest, noReply] := (raw.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected time budget")
    unless [over, rest, send, reply, longest].all (· ≥ 0) &&
        elapsed ≥ 1000000000 && longest ≤ send + reply &&
        elapsed + lead == 39 * 30000000 + over + rest + send + reply &&
        noExchange + lead == 39 * 30000000 + over + rest &&
        noOverrun + lead == 39 * 30000000 + rest + send + reply &&
        noLongest + longest == elapsed && noReply + reply == elapsed do
      throw (IO.userError "invalid duration")
