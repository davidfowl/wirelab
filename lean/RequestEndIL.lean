import RequestEnd
import RequestEndBytes

namespace RequestEndIL
open RequestEnd

-- Whole Release method. ldarg.0, brtrue.s to ldc.i4.1, otherwise
-- ldarg.1, ldc.i4.0, ceq, ret. The control is ldarg.0, ldarg.1, or, ret.
def decode (code : List Nat) : Option Bool :=
  if code == [2,45,5,3,22,254,1,42,23,42] then some true
  else if code == [2,3,96,42] then some false
  else none

def execute (negate : Bool) : Decision := fun closing complete =>
  if closing then true else if negate then complete == false else complete

theorem refines (negate : Bool) : Exact (execute negate) ↔ negate = true := by
  cases negate <;> unfold Exact <;> decide

theorem linked : ∃ negate, decode RequestEndBytes.cil = some negate ∧ Exact (execute negate) := by
  simp only [refines, exists_eq_right_right]
  decide

#print axioms refines
#print axioms linked
end RequestEndIL
