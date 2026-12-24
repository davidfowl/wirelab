import Writes
namespace Reframe
open Chunks

inductive Coding where
  | fixed (n : Nat)
  | chunks

def read (fuel : Nat) (c : Coding) (xs : Bytes) : Option (Bytes × Bytes) :=
  match c with
  | .fixed n => if n ≤ xs.length then some (xs.take n, xs.drop n) else none
  | .chunks => decode fuel xs

def write (chunked : Bool) (ws : List Bytes) (tail : Bytes) : Coding × Bytes :=
  if chunked then (.chunks,encode (Writes.chunks ws) tail)
  else (.fixed ws.flatten.length,ws.flatten ++ tail)

def receive (fuel : Nat) (msg : Coding × Bytes) := read fuel msg.1 msg.2

theorem recover (chunked : Bool) (ws : List Bytes) (tail : Bytes) (fuel : Nat)
    (enough : (Writes.chunks ws).length < fuel) :
    receive fuel (write chunked ws tail) = some (ws.flatten,tail) := by
  cases chunked
  · simp [receive,read,write]
  · simp [receive,read,write,roundTrip _ _ _ enough,Writes.payload]

def forward (fuel : Nat) (msg : Coding × Bytes) (target : Bool)
    (partition : Bytes → List Bytes) : Option (Coding × Bytes) := do
  let (body,rest) ← receive fuel msg
  return write target (partition body) rest

theorem both (src dst : Bool) (ws : List Bytes) (tail : Bytes)
    (partition : Bytes → List Bytes) (same : ∀ xs, (partition xs).flatten = xs)
    (a b : Nat) (ha : (Writes.chunks ws).length < a)
    (hb : (Writes.chunks (partition ws.flatten)).length < b) :
    (forward a (write src ws tail) dst partition).bind (receive b) =
      some (ws.flatten,tail) := by
  unfold forward
  rw [recover _ _ _ _ ha]
  change receive b (write dst (partition ws.flatten) tail) = _
  rw [recover _ _ _ _ hb,same]

theorem shortLength (xs : Bytes) (n fuel : Nat) (h : xs.length < n)
    (dst : Bool) (partition : Bytes → List Bytes) :
    forward fuel (.fixed n,xs) dst partition = none := by
  simp [forward,receive,read,Nat.not_le.mpr h]

example : ([2,1] : Bytes).length = ([1,2] : Bytes).length ∧
    ([2,1] : Bytes) ≠ [1,2] := by decide
end Reframe
#print axioms Reframe.both
#print axioms Reframe.shortLength

namespace Reframe
open Chunks
-- A proxy can preserve the byte count and the boundary yet corrupt data.
def backwards (xs : Bytes) := [xs.reverse]
theorem countOnly (xs : Bytes) : (backwards xs).flatten.length = xs.length := by
  simp [backwards]
example : (forward 2 (write true [[1,2]] [9]) false backwards).bind (receive 2) =
    some ([2,1],[9]) := by
  unfold forward
  rw [recover _ _ _ _ (by decide)]
  rfl
end Reframe
#print axioms Reframe.countOnly
