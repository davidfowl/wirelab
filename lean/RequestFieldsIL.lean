import RequestOnce
import RequestFieldSpec
import RequestFieldBytes

namespace RequestFieldsIL
open RequestOnce StrictLine SectionWire

-- ECMA-335 unsigned comparison, equality, short forward jumps and
-- nonnegative short literals. Fail closed on any other instruction.
def eval (a b : Nat) : Nat → List Nat → List Nat → Option Nat
  | 0, _, _ => none
  | _+1, [0x2a], [x] => some x
  | n+1, 0x02 :: ops, stack => eval a b n ops (a :: stack)
  | n+1, 0x03 :: ops, stack => eval a b n ops (b :: stack)
  | n+1, 0x16 :: ops, stack => eval a b n ops (0 :: stack)
  | n+1, 0x1f :: k :: ops, stack =>
      if k < 128 then eval a b n ops (k :: stack) else none
  | n+1, 0x2d :: delta :: ops, x :: stack =>
      if delta < 128 then eval a b n (if x = 0 then ops else ops.drop delta) stack else none
  | n+1, 0x2b :: delta :: ops, stack =>
      if delta < 128 then eval a b n (ops.drop delta) stack else none
  | n+1, 0xfe :: 0x03 :: ops, y :: x :: stack =>
      eval a b n ops ((if x > y then 1 else 0) :: stack)
  | n+1, 0xfe :: 0x01 :: ops, y :: x :: stack =>
      eval a b n ops ((if x = y then 1 else 0) :: stack)
  | _, _, _ => none

def run (extra : Nat) (length : Bool) := eval extra length.toNat 12 fieldBytes []

theorem compiled (n : Nat) (length : Bool) :
    run n length = some (if n + 2 + length.toNat ≤ 100 then 1 else 0) := by
  cases length <;>
    change some (if (if n > _ then 1 else 0 : Nat) = 0 then 1 else 0) = _ <;>
    simp [Bool.toNat] <;> (repeat' split) <;> first | rfl | omega

theorem nativeAgreement (n : Nat) (length : Bool) (r : Nat) :
    fieldSpec n length r ↔ run n length = some r := by
  rw [compiled]
  cases length <;> simp [fieldSpec,Bool.toNat] <;> split <;> omega

theorem roundTrip (h : Head) (tail : Bytes) (ok : valid h.lines)
    (width : ∀ l ∈ h.lines, l.length ≤ 8192) (size : (encode h.lines).length ≤ 65536) :
    run h.extra.length h.lengthField.isSome = some 1 ↔
    parse decision 102 65536 (encode h.lines ++ tail) = some (h.lines,tail) := by
  rw [← boundary h tail ok, compiled]
  rw [accepts,and_iff_right width,and_iff_left size]
  cases h.lengthField <;> simp [Bool.toNat] <;> (repeat' split) <;> omega

#print axioms compiled
#print axioms nativeAgreement
#print axioms roundTrip
end RequestFieldsIL
