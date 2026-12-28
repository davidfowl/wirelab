import Std

def target : Int := 1000000000
def protect : Int := 925000000
def grace : Int := 50000000

-- start - stamp is the age already earned when the second waiter starts.
-- It enlarges the available scheduling and service budget.
theorem deadline (start stamp notice check_at finish reply : Int) :
    reply - start < target ↔
    (notice - stamp - protect) + (check_at - notice - grace) +
    (finish - check_at) + (reply - finish) <
      target - protect - grace + (start - stamp) := by
  omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [start,stamp,notice,checkAt,finish,reply] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected quiet decision")
    unless stamp ≤ start && start ≤ notice && stamp + protect ≤ notice &&
        notice + grace ≤ checkAt && checkAt ≤ finish && finish ≤ reply do
      throw (IO.userError "invalid confirmation")
    let used := (notice - stamp - protect) + (checkAt - notice - grace) +
                (finish - checkAt) + (reply - finish)
    IO.println s!"{decide (used < target - protect - grace + start - stamp)}"
