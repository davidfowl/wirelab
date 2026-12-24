import Conditions
import TagCallerBytes
namespace TagCaller
open Conditions

-- The normalized Field tuple is forwarded as name then value to the
-- observer. Verify the two local loads and the value argument at the sink.
def forwards : Bool :=
  TagCallerBytes.forward == [17, TagCallerBytes.nameSlot, 17, TagCallerBytes.valueSlot] &&
    TagCallerBytes.nameSlot != TagCallerBytes.valueSlot

-- ldarg.0, ldflda Tags, ldarg.2 value, ldc.i4.0/1, call Tags.Push.
def strength (code field : List Nat) : Option Bool :=
  match code with
  | [2,124,a,b,c,d,4,flag,40,e,f,g,h] =>
    if [a,b,c,d] == field && forwards &&
       [e,f,g,h] == TagCallerBytes.push then
      if flag = 23 then some true else if flag = 22 then some false else none
    else none
  | _ => none

def actual (required : Bool) :=
  if required then strength TagCallerBytes.requiredCode TagCallerBytes.requiredField
  else strength TagCallerBytes.excludedCode TagCallerBytes.excludedField

theorem polarity (required : Bool) : actual required = some required := by
  cases required <;> rfl

theorem comparison (required : Bool) (s : Selected) (f : Field) :
    (actual required).map (fun mode => matchesField mode s f) = some true ↔
      witness required s f := by
  rw [polarity]
  simpa using Conditions.exact required s f

#print axioms comparison
end TagCaller
