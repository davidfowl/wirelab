import Std

-- The next suffix depends on all preceding closed-loop exchanges.
-- Fix their observed off-path durations and the measured lead. If the
-- remainder exhausts the budget, any nonnegative replacement is late.
def target : Int := 1000000000

theorem bound (elapsed lead sleeps other before queue read prep reply
    saving tail : Int)
    (partition : elapsed + lead = sleeps + other + before + queue + read + prep + reply)
    (maxSaving : saving ≤ queue + read + prep)
    (rest : target + lead ≤ sleeps + other + before + reply)
    (afterSend : 0 ≤ tail) : target ≤ elapsed - saving + tail := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length = 8 do throw (IO.userError "expected eight owners")
  for arg in args do
    let some [e,l,s,o,b,q,r,p,v,encoded,worker,allGone] :=
        (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected time partition and bounds")
    unless [s,o,b,q,r,p,v].all (· ≥ 0) && s ≥ 39 * 30000000 &&
        e + l == s + o + b + q + r + p + v &&
        encoded + l == s + o + b + q + r + v &&
        worker + l == s + o + b + v &&
        allGone + l == s + o do
      throw (IO.userError "bad accounting")
