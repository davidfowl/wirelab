import Std

namespace Edge

def interval : Nat := 100000000
def protect : Nat := 925000000
def grace : Nat := 50000000

def checkAfter (age : Nat) : Nat :=
  if age ≥ protect then interval else min interval (protect - age)

-- A protected incumbent cannot cause an immediate spin or a requested
-- sleep beyond its protection. Actual OS scheduling is a separate input.
theorem delay (age : Nat) (h : age < protect) :
    0 < checkAfter age ∧ checkAfter age ≤ interval ∧
    age + checkAfter age = min protect (age + interval) := by
  unfold checkAfter protect interval at *
  split <;> omega

-- Fresh notice, stable incumbent, unchanged demand, waiter starting no
-- earlier than the idle clock and a successful reply after confirmation.
theorem budget (late finish skew : Nat)
    (a : late + finish < 25000000) (b : skew < 25000000) :
    950000000 + skew < protect + late + grace ∧
    protect + late + grace + finish < 1000000000 := by
  unfold protect grace
  omega

end Edge

def main (args : List String) : IO Unit := do
  for arg in args do
    let some age := arg.toNat? | throw (IO.userError "age")
    IO.println s!"{Edge.checkAfter age} {decide (age < Edge.protect)}"
