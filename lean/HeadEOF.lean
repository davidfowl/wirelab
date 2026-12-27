import HeadBytes
import EOFIL
namespace HeadEOF
open HeadBytes EOFIL

-- Restricted IL decoder for three call arguments and the EndOfStreamException
-- handler. Metadata and target checks are external. The extractor also says
-- which of the three reads Session precedes with an awaited Fill.

-- Only the two reads of a request line pass true. The argument selects the
-- answer to an overlong line and has no part in what EOF means.
def roles : Bool := startArg == 23 && retryArg == 23 && fieldArg == 22

theorem arguments : roles = true := by rfl

def wraps : Bool :=
  handler == LocalIL.stloc eofSlot ++ [114] ++ reason ++ LocalIL.ldloc eofSlot ++ [115] ++ constructor ++ [122]

-- The quota branch starts each admitted exchange with ldc.i4.0 and
-- a store to the precise local that the outer handler reads.
def resets : Bool := reset == [22] ++ LocalIL.stloc EOFBytes.committed

theorem admitted : resets = true := by rfl

-- EOF is raised either by Session's Fill before the first byte or by
-- LineBytes inside RequestLine, whose handler wraps it as an incomplete head.
-- Fill leaves the byte available to LineBytes and consumes no input.
-- Session retries the start line once after an empty CRLF (RFC 9112 §2.2).
-- Both paths use the same field reader once the request line is complete.
def outcome (startLine hasData : Bool) (ignored : Bool := false) : Option Action :=
  if !resets || !wraps || !validOuter then none else
    let checkingIdle := if !startLine then fieldWaits else if ignored then retryWaits else startWaits
    some (if checkingIdle && !hasData then .silentClose else .badRequestClose)

theorem idle : outcome true false = some .silentClose := by rfl
theorem retry : outcome true false true = some .silentClose := by rfl
theorem started : outcome true true = some .badRequestClose := by rfl
theorem fields (hasData : Bool) : outcome false hasData = some .badRequestClose := by
  cases hasData <;> rfl

-- Cut the optional CRLF itself at any byte boundary. A lone CR still
-- belongs to the first read. Only a complete CRLF reaches the retry.
theorem prefixCut (n : Nat) (h : n ≤ 2) :
    (if n = 2 then outcome true false true else outcome true (n != 0)) =
      some (if n = 1 then .badRequestClose else .silentClose) := by
  have cuts : n = 0 ∨ n = 1 ∨ n = 2 := by omega
  rcases cuts with rfl | rfl | rfl <;> rfl

-- EOF on an unfinished line, counting only bytes after the optional
-- ignored CRLF. Each complete nonempty line costs at least its CRLF.
theorem exactAfter (ignored : Bool) (lines bytes : Nat) :
    outcome (lines == 0) (bytes != 0) ignored =
      some (if 2*lines+bytes = 0 then .silentClose else .badRequestClose) := by
  cases ignored <;> cases lines <;> cases bytes <;> rfl

theorem exact (lines bytes : Nat) :
    outcome (lines == 0) (bytes != 0) =
      some (if 2*lines+bytes = 0 then .silentClose else .badRequestClose) :=
  exactAfter false lines bytes
end HeadEOF
#print axioms HeadEOF.arguments
#print axioms HeadEOF.admitted
#print axioms HeadEOF.idle
#print axioms HeadEOF.retry
#print axioms HeadEOF.started
#print axioms HeadEOF.fields
#print axioms HeadEOF.prefixCut
#print axioms HeadEOF.exactAfter
#print axioms HeadEOF.exact
