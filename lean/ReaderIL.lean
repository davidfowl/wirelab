import DispatchIL
import OrdinaryIL
import Observed
import ReaderBytes
import LocalIL

namespace ReaderIL
open ReaderBytes
open LocalIL

-- A brtrue on HEAD and the two short branches on code < 200 or
-- code = the extracted no-content constant produce 1. Otherwise ceq compares with the last constant.
def recognized : Bool :=
  choose == ldarg headOnly ++ [0x2d,29] ++
    ldloc status ++ [0x20,200,0,0,0,0x32,18] ++
    ldloc status ++ [0x20,noContent,0,0,0,0x2e,10] ++
    ldloc status ++ [0x20,lastCode,1,0,0,0xfe,1,0x2b,4,0x17,0x2b,1,0x17] ++ stloc emptySlot &&
  invoke == ldloc emptySlot ++ [0x2d,3,0x17,0x2b,1,0x18] ++ ldloc codingSlot ++
    ldloc lengthSlot ++ [0x2c,3,0x17,0x2b,1,0x16,0x28] ++ policy

theorem shape : recognized = true := by rfl
theorem noContentCode : noContent = 204 := by rfl
theorem comparison : 256 + lastCode = 304 := by rfl

def flag (head : Bool) (reply : Nat) : Bool :=
  head || reply < 200 || reply == noContent || reply == 256 + lastCode

-- Defined at the selector call on a path that passed all field checks.
-- Length is absent or a non-null, already validated length string.
def reader (head : Bool) (reply : Nat) (te : Wire.Transfer) (hasLength : Bool) : Option Nat :=
  if !recognized || OrdinaryIL.throws reply != some false then none else
    Selector.execute Observed.code Observed.token Observed.table
      (if flag head reply then 2 else 1) (Selector.transfer te) (if hasLength then 1 else 0)

theorem unsolicited (head : Bool) (te : Wire.Transfer) (hasLength : Bool) :
    reader head 101 te hasLength = none := by
  simp [reader,OrdinaryIL.refusal]

theorem classified (head : Bool) (reply : Nat) (te : Wire.Transfer) (hasLength : Bool)
    (low : 100 ≤ reply) (ordinary : reply ≠ 101) :
    reader head reply te hasLength =
      some (Selector.mode (Wire.decide (Wire.responseRole head false reply)
        te (if hasLength then .valid else .absent))) := by
  have pass : OrdinaryIL.throws reply = some false := by
    change some (reply == 101) = some false
    simp [ordinary]
  have role : (if flag head reply then 2 else 1) =
      Selector.role (Wire.responseRole head false reply) := by
    simp [flag,noContentCode,comparison,Wire.responseRole,ordinary,low]
    split <;> rfl
  have len : (if hasLength then 1 else 0) =
      Selector.length (if hasLength then .valid else .absent) := by cases hasLength <;> rfl
  unfold reader
  rw [shape,pass,role,len]
  exact Observed.selectorCorrect _ _ _

theorem correlated (prior window later : List DispatchIL.Verb) (es : List Outstanding.Event)
    (v : DispatchIL.Verb) (rest : List DispatchIL.Verb)
    (expected : window.drop (Outstanding.finals es) = v :: rest)
    (bound : (prior ++ window ++ later).length ≤ 2147483647)
    (reply : Nat) (te : Wire.Transfer) (present : Bool)
    (low : 100 ≤ reply) (ordinary : reply ≠ 101) :
    ((DispatchIL.cursor prior.length es).bind fun i =>
      (DispatchIL.incoming (prior ++ window ++ later) i (prior.length + window.length)).bind
        fun head => reader head reply te present) =
    some (Selector.mode (Wire.decide (Wire.responseRole (decide (v = .headOnly)) false reply)
        te (if present then .valid else .absent))) := by
  obtain ⟨position,_,_,_,arg,_⟩ := DispatchIL.association prior window later es v rest expected bound
  rw [position,Option.some_bind,arg,Option.some_bind]
  exact classified _ _ _ _ low ordinary

#print axioms shape
#print axioms noContentCode
#print axioms comparison
#print axioms unsolicited
#print axioms classified
#print axioms correlated
end ReaderIL
