import Std

namespace Scan

def interval : Nat := 100000000
def grace : Nat := 50000000
def nextLook (finished : Nat) := finished + (interval - grace)

-- The positive first look and the next decision both retain a whole
-- interval from their respective predecessors. Later execution can only
-- increase separation. The listener checks demand and eligibility anew.
theorem separation (first decision finished again confirm : Nat)
    (a : first + grace ≤ decision) (b : decision ≤ finished)
    (c : nextLook finished ≤ again) (d : again + grace ≤ confirm) :
    first + interval ≤ again ∧ finished + interval ≤ confirm := by
  unfold nextLook interval grace at *
  omega

-- Eight places, eight retained newcomers. Assuming no other vacancy,
-- no cancellation and one retirement per turn, seven more turns must
-- follow the first. This bound needs no assumption of prompt scheduling.
theorem previousMiss (first last : Nat) (one : grace ≤ first)
    (seven : first + 7 * (interval + grace) ≤ last) :
    1000000000 < last := by
  unfold interval grace at *
  omega

-- This is a conditional budget, not a liveness or scheduler guarantee.
-- There must be a successful refill on each turn. All rechecks, dispatch
-- overshoot, response work and client delays share the remaining slack.
theorem eightBudget (first last extra : Nat) (one : first ≤ interval + grace)
    (seven : last ≤ first + 7 * interval + extra) (margin : extra < 150000000) :
    last < 1000000000 := by
  unfold interval grace at *
  omega

end Scan

def main (args : List String) : IO Unit := do
  for arg in args do
    let some finished := arg.toNat? | throw (IO.userError "expected nanoseconds")
    unless finished + Scan.interval + Scan.grace < 2^64 do
      throw (IO.userError "sample outside clock range")
    IO.println s!"{Scan.nextLook finished} {Scan.interval} {Scan.grace}"
