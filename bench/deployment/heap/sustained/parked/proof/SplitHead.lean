import SplitBytes
import WriterIL

namespace SplitHead
open SplitBytes EOFIL

-- The inspector resolves the two member references and checks their
-- positions relative to the handlers. Check the actual two call sequences.
def fill : List Nat := [2, 40] ++ fillToken ++ [40] ++ awaitToken

def ready (code : List Nat) : Option Bool :=
  if code == fill then some true else if code.isEmpty then some false else none

def admitted : Bool := reset == [22] ++ LocalIL.stloc EOFBytes.committed

def wraps : Bool :=
  handler == LocalIL.stloc eofSlot ++ [114] ++ reason ++ LocalIL.ldloc eofSlot ++
    [115] ++ constructor ++ [122]

-- The Boolean still selects start-line overflow handling. It no longer
-- decides where to wait. Only the first two calls may prefetch.
def roles : Bool := startArg == 23 && retryArg == 23 && fieldArg == 22

-- Restrict the model to EOF before a complete head, with no earlier
-- error. A successful Fill observes the next byte without consuming it.
-- An EOF during a prefetch bypasses the LineBytes exception handler.
def outcome (ignored startLine hasData : Bool) : Option Action := do
  guard (roles && admitted && wraps && validOuter)
  let initial ← ready entry
  let next ← ready retry
  let waits := startLine && (if ignored then next else initial)
  return if waits && !hasData then .silentClose else .badRequestClose

theorem retryIdle : outcome true true false = some .silentClose := by rfl
theorem firstIdle : outcome false true false = some .silentClose := by rfl

-- Also cover a cut after just the CR of the optional leading CRLF.
theorem prefixCut (n : Nat) (h : n ≤ 2) :
    outcome (n == 2) true (n == 1) =
      some (if n = 1 then .badRequestClose else .silentClose) := by
  have cuts : n = 0 ∨ n = 1 ∨ n = 2 := by omega
  rcases cuts with rfl | rfl | rfl <;> rfl

-- Same independent requirement as HeadEOF.exactAfter. Count completed
-- nonempty lines and partial bytes after the optional ignored CRLF.
theorem exactAfter (ignored : Bool) (lines bytes : Nat) :
    outcome ignored (lines == 0) (bytes != 0) =
      some (if 2 * lines + bytes = 0 then .silentClose else .badRequestClose) := by
  cases ignored <;> cases lines <;> cases bytes <;> rfl

-- Compose the actual default-status selection and response writer.
-- The clock's Date bytes and successful stream writes are assumptions.
theorem response (ignored : Bool) (lines bytes : Nat) (date : WriterIL.Bytes) :
    WriterIL.deliver (outcome ignored (lines == 0) (bytes != 0)) date =
      some (if 2 * lines + bytes = 0 then none else some (WriterIL.expected 400 date)) := by
  rw [exactAfter]
  split
  · rfl
  · simpa only [EOFIL.beforeCommit] using WriterIL.early date

#print axioms retryIdle
#print axioms firstIdle
#print axioms prefixCut
#print axioms exactAfter
#print axioms response
end SplitHead
