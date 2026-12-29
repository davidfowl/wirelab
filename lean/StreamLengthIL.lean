import StreamLength
import StreamDebitBytes

namespace StreamLengthIL
open StreamLength

-- Whole static method, two nonnegative Int64 arguments. At 0: ldarg.1,
-- ldarg.0, bgt.s 8. Fall through to ldarg.0, ldarg.1, sub, ret.
-- The branch target returns -1 (ldc.i4.m1, conv.i8), represented as none. For the control,
-- bge.s also takes that branch on equality. Reject all other shapes.
def decode (code : List Nat) : Option Bool := do
  let op ← code[2]?
  guard (op = 0x30 ∨ op = 0x2f)
  guard (code == [3, 2, op, 4, 2, 3, 0x59, 0x2a, 0x15, 0x6a, 0x2a])
  return op == 0x30

def compiled : Debit := fun left n => do
  let inclusive ← decode StreamDebitBytes.cil
  if (if inclusive then left < n else left ≤ n) then none else some (left - n)

theorem refines : Refines compiled := by
  have branch : decode StreamDebitBytes.cil = some true := by decide
  intro left n
  simp [compiled, branch]
  split <;> split <;> first | rfl | omega

theorem complete (ns : List Nat) (n : Nat) :
    run compiled n ns = some 0 ↔ ns.sum = n := exact refines ns n

#print axioms refines
#print axioms complete
end StreamLengthIL
