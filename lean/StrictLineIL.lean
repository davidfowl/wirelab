import StrictLine
import Selector
import LineBytes

namespace StrictLineIL
open StrictLine
set_option maxRecDepth 8192
set_option maxHeartbeats 1500000

theorem observed : LineBytes.cells = cells := by rfl

def run (b : Octet) (after : Bool) :=
  Selector.execute LineBytes.code LineBytes.token LineBytes.cells b.val (if after then 1 else 0) 0

theorem lookup (b : Octet) (after : Bool) : run b after = some (decision b after) := by
  unfold run
  change (if 2 * b.val < 2147483648 then
    if (if after then 1 else 0) + 2 * b.val < 2147483648 then
      LineBytes.cells[(if after then 1 else 0) + 2 * b.val]? else none else none) = _
  rw [observed,Nat.mul_comm 2,Nat.add_comm (if after then 1 else 0)]
  cases after <;> simp only [cells,List.getElem?_map,decision] <;>
    simp [List.getElem?_range, show b.val*2 < 512 by omega, show b.val*2+1 < 512 by omega,
          show b.val*2 < 2147483648 by omega,show b.val*2+1 < 2147483648 by omega,
          show (b.val*2+1)/2=b.val by omega,show (b.val*2+1)%2=1 by omega]

def compiled : Table := fun b a => (run b a).getD 0

theorem completeIff (cap : Nat) (src line tail : Bytes) :
    feed compiled cap (.scan []) src = .done line tail ↔ grammar cap src line tail := by
  have eq : compiled = decision := by funext b a; simp [compiled,lookup]
  rw [eq,StrictLine.exact]

theorem payloadDelimiter (src tail : Bytes) :
    feed compiled 0 (.scan []) src = .done [] tail ↔ src = 13 :: 10 :: tail := by
  rw [completeIff]
  simp [grammar]

#print axioms completeIff
#print axioms payloadDelimiter
end StrictLineIL
