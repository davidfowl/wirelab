import DateGate
import ConditionsIL
import DateGateBytes

namespace DateGateIL
open DateGate

def run (tag : Option Bool) (date : Bool) :=
  Selector.execute DateGateBytes.code DateGateBytes.token DateGateBytes.cells (row tag) date.toNat 0

theorem lookup (tag : Option Bool) (date : Bool) :
    run tag date = some (choose tag date).toNat := by
  cases tag with
  | none => cases date <;> rfl
  | some v => cases date <;> cases v <;> rfl

def combine (required excluded : Option Bool) (modified ius ims : Option Nat) (write : Bool) :=
  (run required (before modified ius)).bind fun failed =>
    (run excluded (cached modified ims write)).bind fun blocked =>
      ConditionsIL.run (failed == 1) (blocked == 1) write

theorem compiled (required excluded : Option Bool) (modified ius ims : Option Nat) (write : Bool) :
    combine required excluded modified ius ims write =
      some (spec required excluded modified ius ims write) := by
  have one (b : Bool) : (b.toNat == 1) = b := by cases b <;> rfl
  simp only [combine,lookup,Option.some_bind,one,ConditionsIL.lookup,ordered]

#print axioms compiled
end DateGateIL
