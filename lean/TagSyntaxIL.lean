import TagSyntax
import Selector
import TagBytes

namespace TagSyntaxIL
open TagSyntax
set_option maxRecDepth 4096
set_option maxHeartbeats 800000

theorem observed : TagBytes.cells = cells := by rfl

def run (b : Byte) :=
  Selector.execute TagBytes.code TagBytes.token TagBytes.cells b.val 0 0

theorem lookup (b : Byte) : run b = some (column b) := by
  change TagBytes.cells[b.val]? = _
  rw [observed]
  simp [cells,column,List.getElem?_range,b.isLt]

def compiled : Table := fun b => (run b).getD 0

theorem exact (weak : Bool) (src value tail : Bytes) :
    parse compiled weak src = some (value,tail) ↔
    src = opening weak ++ (value ++ 34 :: tail) ∧ ∀ b ∈ value, legal b := by
  have same : compiled = column := by funext b; simp [compiled,lookup]
  rw [same,TagSyntax.exact]

#print axioms exact
end TagSyntaxIL
