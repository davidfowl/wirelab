import FieldBytes
import FieldSpec
import TrailerPairs

namespace ResponseField
open TrailerPairs

-- RFC 9112 §5 allows optional whitespace after the colon. All three
-- buffered writers choose one space. Only the CRLF lies outside 8192.
def fits (n v : Nat) := decide (0 < n ∧ n + 2 + v ≤ 8192)

theorem unique (n v r : Nat) : fieldSpec n v r ↔ r = (fits n v).toNat := by
  unfold fieldSpec fits
  by_cases ok : 0 < n ∧ n + 2 + v ≤ 8192
  · simp [ok] <;> omega
  · simp [ok] <;> omega

-- The CIL arguments come from nonnegative String.Length values.
-- ble.s and bgt.s check the name first. Two little-endian ldc.i4
-- constants govern the guard and the subtraction before cgt, ceq.
def cil (n v : Nat) : Option Bool := do
  let a ← FieldBytes.cil[6]?
  let b ← FieldBytes.cil[14]?
  guard (FieldBytes.cil == [2,22,49,22,2,32,a,31,0,0,48,14,3,32,b,31,0,0,2,89,254,2,22,254,1,42,22,42])
  if n = 0 ∨ n > 31*256 + a then return false
  return decide ((v : Int) ≤ (31*256 + (b : Int)) - n)

-- Both sub nuw operations in the matched LLVM helper must be defined.
def blood (n v : Nat) : Option Bool := do
  guard (FieldBytes.separator ≤ FieldBytes.ceiling)
  let room := FieldBytes.ceiling - FieldBytes.separator
  if n = 0 ∨ n > room then return false
  guard (n ≤ room)
  return decide (v ≤ room - n)

theorem cilAgreement (n v : Nat) : cil n v = some (fits n v) := by
  by_cases wide : n = 0 ∨ 8190 < n
  · have reject : fits n v = false := by simp [fits]; omega
    simp [cil, FieldBytes.cil, guard, wide, reject]
  · have pos : 0 < n := by omega
    have bound : n ≤ 8190 := by omega
    simp [cil, FieldBytes.cil, guard, wide, fits, pos, bound]
    omega

theorem bloodAgreement (n v : Nat) : blood n v = some (fits n v) := by
  by_cases wide : n = 0 ∨ 8190 < n
  · have reject : fits n v = false := by simp [fits]; omega
    simp [blood, FieldBytes.separator, FieldBytes.ceiling, guard, wide, reject]
  · have pos : 0 < n := by omega
    have bound : n ≤ 8190 := by omega
    simp [blood, FieldBytes.separator, FieldBytes.ceiling, guard, wide, fits, pos, bound]
    omega

-- Carry the single writer-supplied SP into the raw value. The generic
-- field decoder splits only at the first colon and does no OWS trimming.
def spaced (f : Field) : Field :=
  { f with value := 32 :: f.value
           safeValue := by
             intro b hb
             rcases List.mem_cons.mp hb with rfl | member
             · decide
             · exact f.safeValue b member }

def width (f : Field) := (render (spaced f)).bytes.length

theorem measure (f : Field) :
    width f = f.name.length + 2 + f.value.length := by
  simp [width, render, spaced]
  omega

theorem line (f : Field) (r : Nat)
    (native : fieldSpec f.name.length f.value.length r) :
    (r = 1 ↔ width f ≤ 8192) ∧
    cil f.name.length f.value.length = some (decide (width f ≤ 8192)) ∧
    blood f.name.length f.value.length = some (decide (width f ≤ 8192)) := by
  have positive := List.length_pos_iff.mpr f.nonempty
  rw [(unique _ _ _).mp native, cilAgreement, bloodAgreement, measure]
  simp [fits, positive]

#print axioms unique
#print axioms cilAgreement
#print axioms bloodAgreement
#print axioms line
end ResponseField
