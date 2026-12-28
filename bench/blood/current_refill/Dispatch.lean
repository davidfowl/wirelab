import Std

-- For the earliest of eight final suffixes, even instantaneous exchanges
-- cannot beat the deadline when client time alone consumes the budget.
def target : Int := 1000000000
def requested : Int := 39 * 30000000

theorem exhausted (lead write reply late localTime tail elapsed : Int)
    (positive : 0 ≤ write ∧ 0 ≤ reply ∧ 0 ≤ localTime ∧ 0 ≤ tail)
    (total : elapsed + lead = requested + write + reply + late + localTime + tail)
    (floor : target + lead ≤ requested + late) : target ≤ elapsed := by
  omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [lead,w,r,d,c,t,e,floor] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected eight clock readings")
    unless floor + lead ≤ requested + d && [w,r,d,c,t,e].all (· ≥ 0) && e + lead == requested + w + r + d + c + t do
      throw (IO.userError "timing partition")
    IO.println s!"all client floors miss {decide (target ≤ floor)}, actual misses {decide (target ≤ e)}"
