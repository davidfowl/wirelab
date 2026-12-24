import HeadBytes
import EOFIL
namespace HeadEOF
open HeadBytes EOFIL

-- Restricted IL decoder for two call arguments, the prefetch guard and
-- the EndOfStreamException handler. Metadata and target checks are external.
def literal : Nat → Option Bool
  | 22 => some false
  | 23 => some true
  | _ => none

def prefetch (first : Bool) : Option Bool :=
  if guard == [2,123] ++ firstToken ++ [44,95] then some first
  else if guard == [2,123] ++ firstToken ++ [45,95] then some (!first)
  else none

def wraps : Bool :=
  handler == [19,7,114] ++ reason ++ [17,7,115] ++ constructor ++ [122]

-- EOF is raised either by Fill before the first byte or by Line.
-- Fill leaves the byte available to Line and consumes no input.
def outcome (startLine hasData : Bool) : Option Action := do
  if !wraps || !validOuter then none else
    let first ← literal (if startLine then startArg else fieldArg)
    let checkingIdle ← prefetch first
    return if checkingIdle && !hasData then .silentClose else .badRequestClose

theorem idle : outcome true false = some .silentClose := by rfl
theorem started : outcome true true = some .badRequestClose := by rfl
theorem fields (hasData : Bool) : outcome false hasData = some .badRequestClose := by
  cases hasData <;> rfl

-- EOF on any unfinished line. Earlier complete lines and the current
-- prefix are represented separately. Every complete line costs CRLF.
theorem exact (lines bytes : Nat) :
    outcome (lines == 0) (bytes != 0) =
      some (if 2*lines+bytes = 0 then .silentClose else .badRequestClose) := by
  cases lines <;> cases bytes <;> simp [idle,started,fields] <;> split <;> simp_all <;> omega
end HeadEOF
#print axioms HeadEOF.idle
#print axioms HeadEOF.started
#print axioms HeadEOF.fields
#print axioms HeadEOF.exact
