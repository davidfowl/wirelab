import EOFBytes
import ChunkStream

namespace EOFIL
open EOFBytes

-- Restricted decoding of the two filters in Session.MoveNext for the case
-- of an EndOfStreamException raised by awaiting Pump. The metadata reader
-- checks exception regions, member identities, local types and message text.
-- Each ldloc.s below must read the very slot bound by its matching stloc.s.
def pattern (test : List Nat) :=
  [117] ++ eof ++ [37,45,4,38,22,43,11+test.length,19,eofLocal,2,123] ++
  committed ++ test ++ [22,254,3,254,17,38,114] ++ text ++ [17,eofLocal,115] ++ ctor ++ [122]

-- isinst Exception, save and test InvalidDataException or Rejection.
-- Save the catch selector, skip Write if committed, otherwise select
-- Rejection.Status or the literal 400, then Start(status,true) and Write.
def matchesOuter (bytes : List Nat) : Bool :=
  bytes == [117] ++ exception ++ [37,45,4,38,22,43,50,19,exceptionLocal,17,exceptionLocal,12,2,8,116] ++
    exception ++ [125] ++ ex ++ [2,123] ++ ex ++ [117] ++ invalid ++
    [45,16,2,123] ++ ex ++ [117] ++ reject ++ [20,254,3,43,1,23,22,254,3,254,17,
    38,2,23,125] ++ flag ++ [222,0,2,123] ++ flag ++ [19,selectorLocal,17,selectorLocal,23,64,skipHandler,0,0,0,
    2,123] ++ committed ++ [58,skipWrite,0,0,0,7,2,123] ++ ex ++ [117] ++ reject ++
    [19,rejectionLocal,17,rejectionLocal,45,7,32,144,1,0,0,43,7,17,rejectionLocal,111] ++ status ++
    [23,40] ++ start ++ [114] ++ empty ++ [40] ++ concat ++ [40] ++ write

def validOuter : Bool := matchesOuter outer

-- Leave the store untouched but reload the exception slot for get_Status.
-- This mutation must fail even if the compiler renumbers both slots.
theorem wrongReload : matchesOuter (outer.set 127 exceptionLocal) = false := by rfl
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
