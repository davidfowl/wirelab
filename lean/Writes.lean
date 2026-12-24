import Chunks
namespace Writes
open Chunks

-- Application writes do not include a finish event. Only finish emits zero.
def chunks : List Bytes → List Chunk
  | [] => []
  | [] :: ws => chunks ws
  | (b :: bs) :: ws => ⟨b :: bs, by simp⟩ :: chunks ws

theorem payload (ws : List Bytes) :
    (chunks ws).flatMap Chunk.data = ws.flatten := by
  induction ws with
  | nil => rfl
  | cons w ws ih => cases w <;> simp [chunks, ih]

theorem chunksAppend (a b : List Bytes) : chunks (a ++ b) = chunks a ++ chunks b := by
  induction a with
  | nil => rfl
  | cons w ws ih => cases w <;> simp [chunks,ih]

-- Empty writes may flush headers. These equalities concern body octets only.
theorem emptyWrite (before after : List Bytes) (tail : Bytes) :
    encode (chunks (before ++ [] :: after)) tail =
    encode (chunks (before ++ after)) tail := by
  simp [chunksAppend,chunks]

theorem streamRoundTrip (ws : List Bytes) (tail : Bytes) :
    decode ((chunks ws).length+1) (encode (chunks ws) tail) =
      some (ws.flatten,tail) := by
  rw [roundTrip _ _ _ (by omega),payload]

-- A partial write followed by an exception must not turn into a
-- successful end of message. No zero chunk or trailer terminator is emitted.
def interrupted : List Chunk → Bytes
  | [] => []
  | c :: cs => hex c.data.length (13 :: 10 :: (c.data ++ 13 :: 10 :: interrupted cs))

theorem interruption (cs : List Chunk) (fuel : Nat) :
    decode fuel (interrupted cs) = none := by
  induction cs generalizing fuel with
  | nil => cases fuel <;> rfl
  | cons c cs ih =>
    cases fuel with
    | zero => rfl
    | succ f =>
      rw [interrupted, decode, hexRead]
      simp [readSize, c.nonempty, ih f]

theorem unfinishedTrailers (fuel : Nat) (short : Bytes) (h : short.length < 2) :
    decode fuel (48 :: 13 :: 10 :: short) = none := by
  cases fuel with
  | zero => rfl
  | succ f =>
    cases short with
    | nil => rfl
    | cons a xs =>
      cases xs with
      | nil => simp [decode,readSize,unhex]
      | cons => simp at h; omega
end Writes
#print axioms Writes.streamRoundTrip
#print axioms Writes.interruption
#print axioms Writes.unfinishedTrailers
