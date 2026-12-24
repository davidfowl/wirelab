import RequestEnd
import RequestEndInputs

namespace RequestEndNative
open RequestEnd

-- Compare the whole translated contract, including the positive branch.
theorem rattle (closing complete : Bool) (result : Nat) :
    endSpec closing complete result ↔ result = (if policy closing complete then 1 else 0) := by
  cases closing <;> cases complete <;> simp [endSpec, policy]

-- The checked LLVM template branches to true on %arg_0, then on
-- xor(%arg_1, mask). Both arguments are i1.
def blood : Decision := fun closing complete => closing || (complete ^^ mask)

theorem bloodExact : Exact blood := by
  unfold Exact
  decide

#print axioms rattle
#print axioms bloodExact
end RequestEndNative
