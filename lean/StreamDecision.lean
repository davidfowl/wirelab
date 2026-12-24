import StreamCommit
import StreamFitsBytes

namespace StreamDecision
open StreamLength

-- The extracted Rattle clauses must select one answer at every boundary.
theorem rattleAgreement (left n result : Nat) :
    streamFitsSpec left n result ↔ result = (if n ≤ left then 1 else 0) := by
  unfold streamFitsSpec
  split <;> omega

-- The IR template binds arg_1 to the segment length and arg_0 to the
-- remaining count. Both are unsigned. Model the caller's subtraction
-- separately from this extracted comparison.
def bloodFits (left n : Nat) : Bool :=
  if StreamFitsBytes.inclusive then decide (n ≤ left) else decide (n < left)

theorem bloodAgreement (left n : Nat) : bloodFits left n = true ↔ n ≤ left := by
  simp [bloodFits, StreamFitsBytes.inclusive]

def debit (fits : Nat → Nat → Bool) : Debit :=
  fun left n => if fits left n then some (left - n) else none

theorem refines {fits : Nat → Nat → Bool}
    (correct : ∀ left n, fits left n = true ↔ n ≤ left) : Refines (debit fits) := by
  intro left n
  simp [debit, correct]

theorem commit {fits : Nat → Nat → Bool}
    (correct : ∀ left n, fits left n = true ↔ n ≤ left)
    (length : Option Nat) (events : List StreamCommit.Event) :
    StreamCommit.complete (events.foldl (StreamCommit.advance (debit fits)) (.active length)) ↔
      ∃ size, StreamCommit.total events = some size ∧ (length = none ∨ length = some size) :=
  StreamCommit.exact (refines correct) length events

#print axioms rattleAgreement
#print axioms bloodAgreement
#print axioms refines
#print axioms commit
end StreamDecision
