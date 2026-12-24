import SourceRead
import SourceBytes

namespace SourceReadIL
open SourceRead

-- Whole Release CIL body, bool and two nonnegative Int32s.
-- 0 ldarg.0, brfalse.s 6. 3 ldarg.1, brfalse.s 14.
-- 6 ldarg.1, ldarg.2, blt.s 12. 10 return cap. 12 return left.
-- 14 return a small integer literal. No Int32 arithmetic or calls.
def decode (code : List Nat) : Option Nat := do
  let op ← code[14]?
  guard (0x16 ≤ op ∧ op ≤ 0x1e)
  guard (code == [2, 0x2c, 3, 3, 0x2c, 8, 3, 4, 0x32, 2, 4, 0x2a, 3, 0x2a, op, 0x2a])
  return op - 0x16

def execute (probe : Nat) : Window := fun chunked left cap =>
  if chunked && left == 0 then probe else if left < cap then left else cap

theorem exact (probe : Nat) : Refines (execute probe) ↔ probe = 1 := by
  constructor
  · intro h
    simpa [execute] using (h true 0 1 (by decide)).1 rfl
  · rintro rfl c left cap hc
    constructor
    · rintro rfl
      cases c <;> simp [execute, hc]
    · intro h
      simp [execute, Nat.ne_of_gt h]
      split <;> omega

theorem linked : ∃ probe, decode SourceBytes.cil = some probe ∧ Refines (execute probe) := by
  simp only [exact, exists_eq_right_right]
  decide

#print axioms exact
#print axioms linked
end SourceReadIL
