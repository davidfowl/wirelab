import ChunkExt
import TrailerBody

namespace ExtendedBody
open Chunks ChunkExt

def symbolsOf (bs : Bytes) := bs.map (fun b => classify b.toNat)

structure Extension where
  raw : Bytes
  syntaxOK : grammar (symbolsOf raw)

def endLine (q : State) : Bytes → Option Bytes
  | 10 :: rest => if final q then some rest else none
  | _ => none

def readExt (q : State) : Bytes → Option Bytes
  | [] => none
  | b :: bs =>
    if b == 13 then endLine q bs
    else readExt (next q (classify b.toNat)) bs

theorem dead (xs : Word) : xs.foldl next .dead = .dead := by
  induction xs with
  | nil => rfl
  | cons s xs ih => cases s <;> exact ih

theorem skip (q : State) (bs rest : Bytes)
    (ok : final ((symbolsOf bs).foldl next q) = true) :
    readExt q (bs ++ 13 :: 10 :: rest) = some rest := by
  induction bs generalizing q with
  | nil => change final q = true at ok; simp [readExt,endLine,ok]
  | cons b bs ih =>
    change final ((symbolsOf bs).foldl next (next q (classify b.toNat))) = true at ok
    have noCR : b ≠ 13 := by
      intro h; subst b
      have he : next q (classify (13:UInt8).toNat) = .dead := by cases q <;> rfl
      rw [he,dead] at ok
      contradiction
    rw [List.cons_append,readExt,if_neg (by simpa using noCR)]
    exact ih _ ok

def read (xs : Bytes) (acc : Option Nat) : Option (Nat × Bytes) :=
  match xs with
  | [] => none
  | b :: bs =>
    match unhex b with
    | some d => read bs (some (16 * acc.getD 0 + d))
    | none => do
      let n ← acc
      let rest ← readExt .boundary (b::bs)
      return (n,rest)

set_option maxRecDepth 8192 in
set_option maxHeartbeats 2000000 in
theorem first (b : UInt8) (bs : Bytes)
    (ok : final ((symbolsOf (b::bs)).foldl next .boundary) = true) :
    unhex b = none := by
  have h : ∀ x : Fin 256, unhex (UInt8.ofNat x.val) = none ∨
      next .boundary (classify x.val) = .dead := by decide
  have hx := h ⟨b.toNat,b.toNat_lt⟩
  simp only [UInt8.ofNat_toNat] at hx
  rcases hx with good|badByte
  · exact good
  · change final ((symbolsOf bs).foldl next (next .boundary (classify b.toNat))) = true at ok
    rw [badByte,dead] at ok
    contradiction

theorem suffix (e : Extension) (n : Nat) (rest : Bytes) :
    read (e.raw ++ 13 :: 10 :: rest) (some n) = some (n,rest) := by
  obtain ⟨raw,h⟩ := e
  have ok := (exactSyntax .boundary (symbolsOf raw)).mpr h
  change read (raw ++ _) _ = _
  cases raw with
  | nil => rfl
  | cons b bs =>
    have s := skip _ _ rest ok
    rw [List.cons_append] at s
    rw [List.cons_append,read,first b bs ok]
    simp [s]

theorem number (n : Nat) (rest : Bytes) :
    read (hex n rest) none = read rest (some n) := by
  have digs (d : Nat) (h : d < 16) : unhex (digit d) = some d := by
    have all : ∀ i : Fin 16, unhex (digit i.val) = some i.val := by decide
    exact all ⟨d,h⟩
  rw [hex]
  split
  next h => simp [read,digs n h]
  next =>
    rw [number (n/16)]
    have eq : 16 * (n/16) + n%16 = n := by omega
    simp [read,digs (n%16) (by omega),eq]
termination_by n
decreasing_by omega

abbrev Part := Chunk × Extension

def frame : List Part → Extension → Bytes → Bytes
  | [], last, rest => hex 0 (last.raw ++ 13 :: 10 :: rest)
  | (c,e) :: cs, last, rest =>
      hex c.data.length (e.raw ++ 13 :: 10 :: (c.data ++ 13 :: 10 :: frame cs last rest))

def parse (fuel : Nat) (xs : Bytes) : Option TrailerBody.Outcome :=
  match fuel with
  | 0 => none
  | f+1 => do
    let (size,rest) ← read xs none
    if size == 0 then
      let (fields,suffix) ← TrailerPairs.read rest
      return ([],fields,suffix)
    let 13 :: 10 :: next := rest.drop size | none
    let (data,fields,suffix) ← parse f next
    return (rest.take size ++ data,fields,suffix)

theorem delegate (parts : List Part) (last : Extension) (rest : Bytes) (fuel : Nat)
    (enough : parts.length < fuel) :
    parse fuel (frame parts last rest) =
      (TrailerPairs.read rest).map (fun p => (parts.flatMap (fun c => c.1.data),p)) := by
  induction parts generalizing fuel with
  | nil =>
    cases fuel with
    | zero => omega
    | succ f =>
      rw [frame,parse,number,suffix]
      cases h : TrailerPairs.read rest <;> simp [h]
  | cons p ps ih =>
    obtain ⟨c,e⟩ := p
    cases fuel with
    | zero => omega
    | succ f =>
      have h : ps.length < f := by simp at enough; omega
      rw [frame,parse,number,suffix]
      simp [c.nonempty,ih f h]
      cases TrailerPairs.read rest <;> rfl

theorem roundTrip (parts : List Part) (last : Extension) (fs : List TrailerPairs.Field) (tail : Bytes) :
    parse (parts.length+1) (frame parts last (TrailerPairs.write fs ++ tail)) =
    some (parts.flatMap (fun c => c.1.data),fs.map (fun f => (f.name,f.value)),tail) := by
  rw [delegate _ _ _ _ (by omega),TrailerPairs.pairsAndSuffix]
  rfl

theorem missingLF (parts : List Part) (last : Extension) (fs : List TrailerPairs.Field) :
    parse (parts.length+1) (frame parts last (Trailers.encode (fs.map TrailerPairs.render) ++ [13])) = none := by
  rw [delegate _ _ _ _ (by omega)]
  unfold TrailerPairs.read
  rw [Trailers.hidden]
  rfl

#print axioms skip
#print axioms suffix
#print axioms roundTrip
#print axioms missingLF
end ExtendedBody
