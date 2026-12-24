import Writes
import TrailerPairs

namespace TrailerBody
open Chunks
abbrev Fields := List (Bytes × Bytes)
abbrev Outcome := Bytes × Fields × Bytes

-- The section begins immediately after the zero-size line. Its blank
-- terminator belongs to the trailer reader, even for an empty list.
def frame : List Chunk → Bytes → Bytes
  | [], rest => 48 :: 13 :: 10 :: rest
  | c :: cs, rest =>
      hex c.data.length (13 :: 10 :: (c.data ++ 13 :: 10 :: frame cs rest))

def parse (fuel : Nat) (xs : Bytes) : Option Outcome :=
  match fuel with
  | 0 => none
  | f+1 => do
    let (size,rest) ← readSize xs none
    if size == 0 then
      let (fields,suffix) ← TrailerPairs.read rest
      return ([],fields,suffix)
    let 13 :: 10 :: next := rest.drop size | none
    let (data,fields,suffix) ← parse f next
    return (rest.take size ++ data,fields,suffix)

theorem delegate (cs : List Chunk) (rest : Bytes) (fuel : Nat) (enough : cs.length < fuel) :
    parse fuel (frame cs rest) =
      (TrailerPairs.read rest).map (fun p => (cs.flatMap Chunk.data,p)) := by
  induction cs generalizing fuel with
  | nil =>
    cases fuel with
    | zero => omega
    | succ f =>
      change (do let (fields,suffix) ← TrailerPairs.read rest; pure ([],fields,suffix)) = _
      cases TrailerPairs.read rest <;> rfl
  | cons c cs ih =>
    cases fuel with
    | zero => omega
    | succ f =>
      have h : cs.length < f := by simp at enough; omega
      rw [frame,parse,hexRead]
      simp [readSize,c.nonempty,ih f h]
      cases TrailerPairs.read rest <;> rfl

theorem complete (ws : List Bytes) (fs : List TrailerPairs.Field) (suffix : Bytes) :
    parse ((Writes.chunks ws).length+1)
      (frame (Writes.chunks ws) (TrailerPairs.write fs ++ suffix)) =
      some (ws.flatten,fs.map (fun f => (f.name,f.value)),suffix) := by
  rw [delegate _ _ _ (by omega),TrailerPairs.pairsAndSuffix,Writes.payload]
  rfl

theorem truncated (ws : List Bytes) (fs : List TrailerPairs.Field) :
    parse ((Writes.chunks ws).length+1)
      (frame (Writes.chunks ws) (Trailers.encode (fs.map TrailerPairs.render) ++ [13])) = none := by
  rw [delegate _ _ _ (by omega)]
  unfold TrailerPairs.read
  rw [Trailers.hidden]
  rfl

theorem emptyCompatible (cs : List Chunk) (suffix : Bytes) :
    frame cs (TrailerPairs.write [] ++ suffix) = Chunks.encode cs suffix := by
  induction cs with
  | nil => rfl
  | cons c cs ih => rw [frame,Chunks.encode,ih]

end TrailerBody
#print axioms TrailerBody.complete
#print axioms TrailerBody.truncated
#print axioms TrailerBody.emptyCompatible
