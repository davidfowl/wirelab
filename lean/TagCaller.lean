import Conditions
import TagCallerBytes
namespace TagCaller
open Conditions

-- Model only the argument preparation after a matching field-name branch.
-- ldarg.0, ldflda Tags, ldloc.s value, ldc.i4.0/1, call Tags.Push.
def strength (code field : List Nat) : Option Bool :=
  match code with
  | [2,124,a,b,c,d,17,slot,flag,40,e,f,g,h] =>
    if [a,b,c,d] == field && slot == TagCallerBytes.valueSlot &&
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
