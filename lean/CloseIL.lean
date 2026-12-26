import CloseBytes
import LocalIL

namespace CloseIL
open CloseBytes

-- bge.s skips both the close test and the exception on final responses.
-- brfalse.s skips just the exception. Decode the resolved Boolean field
-- independently so a substituted nomination has an executable meaning.
def recognized : Bool :=
  guard == LocalIL.ldloc status ++ [0x20,200,0,0,0,0x2f,19] ++
    LocalIL.ldloc options ++ [0x7b] ++ field ++ [0x2c,11,0x72] ++ message ++ [0x73] ++ error ++ [0x7a]

def refuse (code : Nat) (stop nominated : Bool) : Option Bool :=
  if !recognized then none
  else if 200 ≤ code then some false
  else if field == closing then some stop
  else if field == nomination then some nominated
  else none

theorem shape : recognized = true := by rfl
theorem operand : field = closing := by rfl

theorem exactRule (code : Nat) (stop nominated : Bool) :
    refuse code stop nominated = some (decide (code < 200) && stop) := by
  by_cases h : 200 ≤ code
  · simp [refuse,shape,h,Nat.not_lt.mpr h]
  · simp [refuse,shape,operand,h,Nat.lt_of_not_le h]

theorem noGrant (nominated : Bool) : refuse 100 true nominated = some true := by
  rw [exactRule]; rfl

#print axioms shape
#print axioms operand
#print axioms exactRule
#print axioms noGrant
end CloseIL
