import Outbound
import Positional

namespace ResponseLength

-- RFC 9110 §8.6. The writer divides by ten. The reader uses the existing
-- checked multiply/add scanner and its independent positional specification.
def digits (n : Nat) : List Nat :=
  if n < 10 then [48 + n] else digits (n / 10) ++ [48 + n % 10]
termination_by n
decreasing_by omega

theorem rendered (n : Nat) :
    digits n ≠ [] ∧ (∀ b ∈ digits n, Decimal.valid b) ∧
    Decimal.value 0 (digits n) = n := by
  induction n using Nat.strongRecOn with
  | ind n ih =>
    rw [digits]
    split
    · simp [Decimal.valid, Decimal.value] <;> omega
    · obtain ⟨_, ok, numeric⟩ := ih (n / 10) (by omega)
      refine ⟨by simp, ?_, ?_⟩
      · intro b hb
        rcases List.mem_append.mp hb with prev | last
        · exact ok b prev
        · simp at last
          unfold Decimal.valid
          omega
      · unfold Decimal.value at *
        rw [List.foldl_append, numeric]
        simp
        omega

theorem roundTrip (n : Nat) :
    Decimal.parse (digits n) = some n ↔ n ≤ Decimal.limit := by
  obtain ⟨ne, ok, num⟩ := rendered n
  rw [Decimal.parseIff, and_iff_right ne, and_iff_right ok, num]
  simp

theorem segmented (n : Nat) (parts : List (List Nat)) (cover : parts.flatten = digits n)
    (small : n ≤ Decimal.limit) :
    parts.foldlM Decimal.scan 0 = some n := by
  rw [Decimal.countBytes, cover]
  have parsed := (roundTrip n).mpr small
  have ne := (rendered n).1
  cases eq : Decimal.scan 0 (digits n) with
  | none => simp [Decimal.parse, ne, eq] at parsed
  | some k =>
    by_cases ok : k ≤ Decimal.limit <;> simp [Decimal.parse, ne, eq, ok] at parsed
    exact congrArg some parsed

abbrev Bytes := List UInt8
def fieldName : Bytes := "Content-Length: ".toUTF8.data.toList
def crlf : Bytes := [13, 10]

theorem fieldBytes : fieldName = [67,111,110,116,101,110,116,45,76,101,110,103,116,104,58,32] := by
  decide

-- Start immediately after the preceding field or the status line.
def finish (n plan : Nat) (rest : Bytes) : Bytes :=
  if plan ≥ 2 then
    fieldName ++ ((digits n).map UInt8.ofNat ++ (crlf ++ crlf ++ rest))
  else crlf ++ rest

def strip (literal input : Bytes) : Option Bytes :=
  if input.take literal.length = literal then some (input.drop literal.length) else none

theorem stripAppend (literal rest : Bytes) :
    strip literal (literal ++ rest) = some rest := by simp [strip]

def splitDigits : Bytes → List Nat × Bytes
  | [] => ([], [])
  | b :: bs =>
    if b = 13 then ([], b :: bs) else
      let (ds, rest) := splitDigits bs
      (b.toNat :: ds, rest)

theorem splitAtCR (ds : List Nat) (rest : Bytes) (ok : ∀ b ∈ ds, Decimal.valid b) :
    splitDigits (ds.map UInt8.ofNat ++ (crlf ++ crlf ++ rest)) =
      (ds, crlf ++ crlf ++ rest) := by
  induction ds with
  | nil => simp [crlf, splitDigits]
  | cons d ds ih =>
    rw [List.forall_mem_cons] at ok
    have bounds := ok.1
    unfold Decimal.valid at bounds
    have repr : (UInt8.ofNat d).toNat = d := by
      simp [UInt8.toNat_ofNat, Nat.mod_eq_of_lt (show d < 256 by omega)]
    have notCR : UInt8.ofNat d ≠ 13 := by
      intro h
      rw [h] at repr
      change 13 = d at repr
      omega
    simp only [List.map_cons, List.cons_append, splitDigits, notCR, ↓reduceIte, ih ok.2, repr]

-- This is a decoder for the canonical tail produced by the buffered writers.
-- It receives no size, plan or offset from the sender.
def readEnd (input : Bytes) : Option (Option Nat × Bytes) := do
  if let some rest := strip crlf input then return (none, rest)
  let afterName ← strip fieldName input
  let (ds, tail) := splitDigits afterName
  let n ← Decimal.parse ds
  let rest ← strip (crlf ++ crlf) tail
  return (some n, rest)

theorem recover (n p : Nat) (rest : Bytes) (small : n ≤ Decimal.limit) :
    readEnd (finish n p rest) = some ((if p ≥ 2 then some n else none), rest) := by
  unfold finish
  split
  · have present (bs : Bytes) : strip crlf (fieldName ++ bs) = none := by
      simp [strip, crlf, fieldBytes]
    simp [readEnd, present, -List.append_assoc, stripAppend, splitAtCR _ rest (rendered n).2.1,
      (roundTrip n).mpr small, *]
  · simp [readEnd, stripAppend, *]

def read (status : Nat) (head : Bool) (input : Bytes) : Option Bytes := do
  let (field, data) ← readEnd input
  match field with
  | some n => Outbound.receive status n head 2 data
  | none => Outbound.receive status 0 head 1 data

theorem boundary (s : Nat) (h : Bool) (body suffix : Bytes) (p : Nat)
    (native : outboundSpec s body.length h p) (accepted : p ≠ 0)
    (small : body.length ≤ Decimal.limit) :
    read s h (finish body.length p (Outbound.send p body suffix)) = some suffix := by
  have selected := (Outbound.unique s body.length p h).mp native
  have known := Outbound.suffix s h body suffix p selected accepted
  unfold read
  rw [recover _ _ _ small]
  by_cases hasLength : p ≥ 2
  · simpa [Outbound.receive, hasLength] using known
  · have omitted : s = 204 ∨ s = 304 := by
      unfold Outbound.policy at selected
      by_cases other : s = 204 ∨ s = 304
      · exact other
      simp only [if_neg other] at selected
      split at selected <;> first | omega | split at selected <;> omega
    rcases omitted with rfl | rfl <;>
      simp [hasLength, Outbound.receive, Wire.decide, Wire.responseRole, Outbound.send, show p ≠ 3 by omega]

-- A longer declaration can consume a byte of the successor even if the
-- status, decision and body bytes are all correct.
theorem shifted (b : UInt8) (rest : Bytes) :
    read 205 false (finish 1 2 (b :: rest)) = some rest := by
  unfold read
  rw [recover _ _ _ (by decide)]
  simp [Outbound.receive, Wire.decide, Wire.responseRole]

#print axioms shifted
#print axioms recover
#print axioms boundary
#print axioms segmented
end ResponseLength
