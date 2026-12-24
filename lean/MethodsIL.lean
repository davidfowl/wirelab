import Methods
import Selector
import MethodBytes

namespace MethodsIL
open Methods

def run (r : Resource) (v : Verb) :=
  Selector.execute MethodBytes.code MethodBytes.token MethodBytes.cells (row r) (col v) 0

theorem lookup (r : Resource) (v : Verb) : run r v = some (decision r v) := by
  cases r <;> cases v <;> rfl

theorem implementsContract (r : Resource) (v : Verb) :
    ∃ n, run r v = some n ∧ contract r v n :=
  ⟨_,lookup r v,Methods.exact r v⟩

theorem inviteOnlyAllowed (r : Resource) (v : Verb) (e b : Bool) :
    admission ((run r v).getD 501) e b = .invite ↔ e ∧ b ∧ v ∈ advertised r := by
  rw [lookup]
  exact invitation r v e b

#print axioms implementsContract
#print axioms inviteOnlyAllowed
end MethodsIL
