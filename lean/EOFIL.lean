import EOFBytes
import LocalIL
import ChunkStream

namespace EOFIL
open EOFBytes

-- Restricted decoding of the two filters in Session or ProcessRequest for the case
-- of an EndOfStreamException raised by awaiting Pump. The metadata reader
-- checks exception regions, member identities, local types and message text.
-- Each ldloc.s below must read the very slot bound by its matching stloc.s.
def pattern (test : List Nat) :=
  [117] ++ eof ++ [37,45,4,38,22,43,6+test.length,19,eofLocal] ++
  LocalIL.ldloc committed ++ test ++ [22,254,3,254,17,38,114] ++ text ++ [17,eofLocal,115] ++ ctor ++ [122]

-- isinst Exception, save and test InvalidDataException or Rejection.
-- Save the catch selector, skip Write if committed, otherwise select
-- Rejection.Status or the literal 400, then the awaited WriteError(status) call.
def matchesOuter (bytes : List Nat) : Bool :=
  bytes == [117] ++ exception ++ [37,45,4,38,22,43,36,19,exceptionLocal,17,exceptionLocal,116] ++
    exception ++ [19,savedLocal,17,savedLocal,117] ++ invalid ++
    [45,12,17,savedLocal,117] ++ reject ++ [20,254,3,43,1,23,22,254,3,254,17,
    38,23] ++ LocalIL.stloc selectorLocal ++ [222,0] ++ LocalIL.ldloc selectorLocal ++
    [23,46,2,222,skipHandler] ++
    LocalIL.ldloc committed ++ [45,skipWrite,2,17,savedLocal,117] ++ reject ++
    [19,rejectionLocal,17,rejectionLocal,45,7,32,144,1,0,0,43,7,17,rejectionLocal,111] ++ status ++
    [40] ++ write

def validOuter : Bool := matchesOuter outer

-- Leave the store untouched but reload the exception slot for get_Status.
-- This mutation must fail even if the compiler renumbers both slots.
-- The operand precedes the two five-byte calls, regardless of selector width.
theorem wrongReload : matchesOuter (outer.set (outer.length - 11) savedLocal) = false := by rfl
#print axioms wrongReload

def catches (sent : Bool) : Option Bool :=
  if inner == pattern [22,254,1] then some (!sent) -- ldc.i4.0, ceq
  else if inner == pattern [] then some sent
  else none

inductive Action where
  | silentClose
  | badRequestClose
  deriving DecidableEq

def onBodyEOF (sent : Bool) : Option Action := do
  if !validOuter then none else
    let translated ← catches sent
    return if translated && !sent then .badRequestClose else .silentClose

theorem recognizes : validOuter = true := by rfl
theorem translates (sent : Bool) : catches sent = some (!sent) := by cases sent <;> rfl
theorem beforeCommit : onBodyEOF false = some .badRequestClose := by rfl
theorem afterCommit : onBodyEOF true = some .silentClose := by rfl

-- The bridge assumes that an incomplete read raises the EOF exception
-- and the committed bit records whether a final head has been written.
def onEnd (sent : Bool) (fuel : Nat) (reads : List Chunks.Bytes) : Option Action :=
  match ChunkStream.finish (reads.foldl ChunkStream.feed (ChunkStream.start fuel [])) with
  | none => onBodyEOF sent
  | some _ => none

theorem cut (sent : Bool) (fuel : Nat) (reads : List Chunks.Bytes)
    (missing payload : Chunks.Bytes)
    (complete : Chunks.decode fuel (reads.flatten ++ missing) = some (payload,[]))
    (short : missing ≠ []) :
    onEnd sent fuel reads = some (if sent then .silentClose else .badRequestClose) := by
  unfold onEnd
  rw [ChunkStream.properPrefix _ _ _ _ complete short]
  cases sent
  · exact beforeCommit
  · exact afterCommit

#print axioms recognizes
#print axioms translates
#print axioms beforeCommit
#print axioms afterCommit
#print axioms cut
end EOFIL
