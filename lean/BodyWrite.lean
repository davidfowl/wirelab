import Outbound
import BodyWriteBytes

namespace BodyWrite

-- Recognize all of SelectWrite. Offset 14 compares two nonnegative
-- Int32 lengths. ble.s includes an exact fit, blt.s excludes it.
def decode (code : List Nat) : Option Bool := do
  let cmp ← code[14]?
  guard (cmp = 0x31 ∨ cmp = 0x32)
  guard (code == [2, 0x19, 0x33,3, 4, 0x2d,2, 0x16,0x2a,
                  3, 0x2d,4, 4,5,cmp,2, 0x18,0x2a, 0x17,0x2a])
  return cmp == 0x31

inductive Placement where
  | suppress | combined | separate
  deriving DecidableEq

open Placement

def compiled (plan size free : Nat) (chunks : Bool) : Option Placement :=
  (decode BodyWriteBytes.cil).map fun inclusive =>
    if plan ≠ 3 ∨ size = 0 then suppress
    else if chunks then separate
    else if (if inclusive then size ≤ free else size < free) then combined
    else separate

theorem exactFit (n : Nat) (positive : n > 0) :
    compiled 3 n n false = some combined := by
  have ok : decode BodyWriteBytes.cil = some true := by decide
  simp [compiled, ok, Nat.ne_of_gt positive]

theorem selection (p n free : Nat) (chunks : Bool) :
    compiled p n free chunks = some
      (if p = 3 ∧ 0 < n then
         if chunks = false ∧ n ≤ free then combined else separate
       else suppress) := by
  have ok : decode BodyWriteBytes.cil = some true := by decide
  cases chunks <;> simp [compiled, ok] <;> (repeat' split) <;> first | rfl | omega

-- A combined write and two complete writes have the same content
-- after the head. This theorem excludes chunk framing and failed writes.
def payload (whereTo : Placement) (body : List UInt8) : List UInt8 :=
  match whereTo with
  | suppress => []
  | combined | separate => body

theorem boundary (s free : Nat) (h : Bool) (body rest : List UInt8) (p : Nat)
    (selected : p = Outbound.policy s body.length h) (accepted : p ≠ 0) :
    (compiled p body.length free false).bind (fun placement =>
      Outbound.receive s body.length h p (payload placement body ++ rest)) = some rest := by
  rw [selection]
  have known := Outbound.suffix s h body rest p selected accepted
  have same (c : Prop) [Decidable c] : payload (if c then combined else separate) body = body := by
    split <;> rfl
  simp only [Option.some_bind, same]
  by_cases hp : p = 3
  · by_cases n : 0 < body.length
    · simpa [hp, n, same, Outbound.send] using known
    · have empty : body = [] := List.length_eq_zero_iff.mp (by omega)
      simpa [hp, empty, payload, Outbound.send] using known
  · simpa [hp, payload, Outbound.send] using known

#print axioms exactFit
#print axioms selection
#print axioms boundary
end BodyWrite
