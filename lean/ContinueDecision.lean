import ContinueWait
import ContinueBytes

namespace ContinueDecision
open ContinueWait

theorem rattleAgreement (s n result : Nat) :
    continueSpec s n result ↔ result = decision s n := by
  unfold continueSpec decision
  repeat' first | split
  all_goals omega

-- Release OnContinueHead. The first three branches reject invalid codes
-- and 101. The next tests the final cutoff, then the remaining count.
-- The last beq.s selects Send over Wait. Require the exact branch targets,
-- return values and signed, nonnegative short literal for that comparison.
def image (grant : Nat) : List Nat :=
  [2,31,100,50,13, 2,31,101,46,8, 2,32,87,2,0,0,49,2, 25,42,
   2,32,200,0,0,0,50,2, 24,42, 3,45,2, 25,42, 2,31,grant,46,2, 22,42, 23,42]

def decode : Option Nat := do
  let g ← ContinueBytes.cil[37]?
  guard (g < 128)
  guard (ContinueBytes.cil == image g)
  return g

-- Also the matched Blood blocks bb_0 through bb_10 (invalid),
-- bb_12 (final), bb_16 (budget), bb_20 (grant). Natural comparisons
-- agree on nonnegative Int32 inputs and unsigned i64 inputs respectively.
def dispatch (finalCode grant s n : Nat) : Nat :=
  if s < 100 ∨ s = 101 ∨ s > 599 then 3
  else if finalCode ≤ s then 2
  else if n = 0 then 3
  else if s = grant then 1
  else 0

def cil : Gate := fun s n =>
  match decode with
  | some g => dispatch 200 g s n
  | none => 3

def blood : Gate := dispatch ContinueBytes.finalStatus ContinueBytes.grant

private theorem agreement : Refines (dispatch 200 100) := by
  intro s n
  unfold dispatch decision
  repeat' first | split
  all_goals omega

theorem cilAgreement : Refines cil := by
  have valid : decode = some 100 := by decide
  intro s n
  simp only [cil, valid]
  exact agreement s n

theorem bloodAgreement : Refines blood := agreement

#print axioms rattleAgreement
#print axioms cilAgreement
#print axioms bloodAgreement
end ContinueDecision
