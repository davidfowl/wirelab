import Std

namespace Chunks
abbrev Bytes := List UInt8

def digit (n : Nat) : UInt8 :=
  UInt8.ofNat (if n < 10 then 48+n else 87+n)

def unhex (b : UInt8) : Option Nat :=
  if 48 ≤ b && b ≤ 57 then some (b.toNat-48)
  else if 65 ≤ b && b ≤ 70 then some (b.toNat-55)
  else if 97 ≤ b && b ≤ 102 then some (b.toNat-87)
  else none

private theorem digitOK (n : Nat) (h : n < 16) :
    digit n ≠ 13 ∧ unhex (digit n) = some n := by
  have all : ∀ i : Fin 16, digit i.val ≠ 13 ∧ unhex (digit i.val) = some i.val := by decide
  exact all ⟨n,h⟩

def hex (n : Nat) (tail : Bytes) : Bytes :=
  if n < 16 then digit n :: tail else hex (n/16) (digit (n%16) :: tail)
termination_by n
decreasing_by omega

def readSize (xs : Bytes) (acc : Option Nat) : Option (Nat × Bytes) :=
  match xs with
  | [] => none
  | x :: rest =>
    if x == 13 then
      match acc, rest with
      | some n, 10 :: tail => some (n,tail)
      | _, _ => none
    else match unhex x with
      | some d => readSize rest (some (16 * acc.getD 0 + d))
      | none => none

theorem hexRead (n : Nat) (tail : Bytes) :
    readSize (hex n tail) none = readSize tail (some n) := by
  rw [hex]
  split
  next h => simp [readSize, (digitOK n h).1, (digitOK n h).2]
  next h =>
    rw [hexRead (n/16)]
    have d := digitOK (n%16) (by omega)
    have eq : 16 * (n/16) + n%16 = n := by omega
    simp [readSize, d.1, d.2, eq]
termination_by n
decreasing_by omega

structure Chunk where
  data : Bytes
  nonempty : data.length ≠ 0

def encode : List Chunk → Bytes → Bytes
  | [], tail => 48 :: 13 :: 10 :: 13 :: 10 :: tail
  | c :: cs, tail =>
    hex c.data.length (13 :: 10 :: (c.data ++ 13 :: 10 :: encode cs tail))

def decode (fuel : Nat) (xs : Bytes) : Option (Bytes × Bytes) :=
  match fuel with
  | 0 => none
  | f+1 => do
    let (size, rest) ← readSize xs none
    let 13 :: 10 :: next := rest.drop size | none
    if size == 0 then return ([],next)
    let (other, suffix) ← decode f next
    return (rest.take size ++ other, suffix)

theorem roundTrip (cs : List Chunk) (tail : Bytes) (fuel : Nat) (enough : cs.length < fuel) :
    decode fuel (encode cs tail) = some (cs.flatMap Chunk.data,tail) := by
  induction cs generalizing fuel with
  | nil =>
    cases fuel with
    | zero => omega
    | succ f => rfl
  | cons c cs ih =>
    cases fuel with
    | zero => omega
    | succ f =>
      have h : cs.length < f := by simp at enough; omega
      rw [encode, decode, hexRead]
      simp [readSize, c.nonempty, ih f h]
end Chunks

-- Emit a binary interoperability fixture with hexadecimal size boundaries.
open Chunks in
def emitChunks : IO Unit := do
  let lengths := [1, 15, 16, 255, 256, 4095, 4096]
  let mut parts : List Chunk := []
  for n in lengths do
    let data := (List.range n).map UInt8.ofNat
    if h : data.length ≠ 0 then
      parts := parts ++ [⟨data,h⟩]
  let out ← IO.getStdout
  out.write (ByteArray.mk (encode parts []).toArray)
