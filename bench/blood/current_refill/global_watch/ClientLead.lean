import Std

-- Replace only the observed lead. No duration after the first send
-- changes. A suffix exactly at one second is already too late.
theorem late (first last waiter lead attempt fixed tail : Int)
    (h₁ : lead = waiter - first) (h₂ : attempt = last - waiter)
    (h₃ : fixed = attempt + lead - 200000000)
    (cost : last - first ≥ 1200000000) (rest : tail ≥ 0) :
    fixed + tail ≥ 1000000000 := by
  omega

def main (args : List String) : IO Unit := do
  unless args.length = 9 * 8 do throw (IO.userError "expected nine launches")
  for arg in args do
    let some [attempt, lead, fixed] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected three times")
    unless lead ≥ 0 && attempt > 0 && attempt + lead ≥ 39 * 30000000 &&
        fixed == attempt + lead - 200000000 do
      throw (IO.userError "incorrect lead adjustment")
