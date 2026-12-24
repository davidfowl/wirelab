import Conditions
import Selector
import ConditionBytes
namespace ConditionsIL
open Conditions

def run (failed excluded write : Bool) :=
  Selector.execute ConditionBytes.code ConditionBytes.token ConditionBytes.cells
    (row failed excluded) (if write then 1 else 0) 0

theorem lookup (failed excluded write : Bool) :
    run failed excluded write = some (decision failed excluded write) := by
  cases failed <;> cases excluded <;> cases write <;> rfl

theorem outcome (s : Selected) (m n : Field) (write : Bool) :
    ∃ status, run (failsMatch s m) (matchesField false s n) write = some status ∧
      contract s m n write status :=
  ⟨_,lookup _ _ _,precedence s m n write⟩

#print axioms outcome
end ConditionsIL
