import ResponseLength
import OutboundBytes

namespace Outbound

-- The LLVM template uses unsigned status comparisons and size equality.
open OutboundBytes in
def blood (s n : Nat) (h : Bool) : Nat :=
  if s < low ∨ high < s then 0
  else if s = nocontent ∨ s = unchanged then (if n = 0 then 1 else 0)
  else if s = reset then (if n = 0 then resetplan else 0)
  else if h then headplan else 3

open OutboundBytes in
theorem bloodAgreement (s n : Nat) (h : Bool) : blood s n h = policy s n h := by
  cases h <;> simp [blood, policy, low, high, nocontent, unchanged, reset, resetplan, headplan]
    <;> (repeat' split) <;> omega

-- Recognize the entire Release method. The two short ldc.i4 opcodes at
-- 54 and 61 encode the results for empty 205 and ordinary HEAD respectively.
def decode (code : List Nat) : Option (Nat × Nat) := do
  let r ← code[54]?
  let h ← code[61]?
  guard (0x16 ≤ r ∧ r ≤ 0x1e ∧ 0x16 ≤ h ∧ h ≤ 0x1e)
  guard (code == [
    2, 0x20, 200,0,0,0, 0x32,8, 2, 0x20, 87,2,0,0, 0x31,2, 0x16,0x2a,
    2, 0x20, 204,0,0,0, 0x2e,8, 2, 0x20, 48,1,0,0, 0x33,7,
    3, 0x2c,2, 0x16,0x2a, 0x17,0x2a,
    2, 0x20, 205,0,0,0, 0x33,7, 3, 0x2c,2, 0x16,0x2a, r,0x2a,
    4, 0x2d,2, 0x19,0x2a, h,0x2a])
  return (r - 0x16, h - 0x16)

-- The first two branches are signed blt.s and ble.s. The remaining
-- branches test equality, zero length and the canonical Boolean argument.
def cilPlan (ops : Nat × Nat) (s : Int) (n : Nat) (h : Bool) : Nat :=
  if s < 200 then 0
  else if s ≤ 599 then
    if s = 204 ∨ s = 304 then (if n = 0 then 1 else 0)
    else if s ≠ 205 then (if h then ops.2 else 3)
    else if n = 0 then ops.1 else 0
  else 0

def compiled (s : Int) (n : Nat) (h : Bool) :=
  (decode OutboundBytes.cil).map (fun ops => cilPlan ops s n h)

theorem csharpAgreement (s : Int) (n : Nat) (h : Bool) :
    compiled s n h = some (policy s.toNat n h) := by
  have ok : decode OutboundBytes.cil = some (2, 2) := by decide
  cases h <;> simp [compiled, ok, cilPlan, policy] <;> (repeat' split) <;> omega

-- Any result satisfying the native postconditions has the same disposition
-- as both extracted helpers. For an accepted result, the modeled wire reader
-- starts the next response exactly at the suffix, whatever those bytes are.
theorem boundary (s : Nat) (h : Bool) (body rest : List UInt8) (p : Nat)
    (native : outboundSpec s body.length h p) :
    blood s body.length h = p ∧ compiled s body.length h = some p ∧
    (p ≠ 0 → receive s body.length h p (send p body rest) = some rest) := by
  have selected := (unique s body.length p h).mp native
  refine ⟨(bloodAgreement s body.length h).trans selected.symm, ?_, suffix s h body rest p selected⟩
  simp [csharpAgreement, selected]

-- Extend the agreement through the modeled Content-Length line and
-- terminating blank line. The reader is given only the status and method.
theorem wireBoundary (s : Nat) (h : Bool) (body rest : List UInt8) (p : Nat)
    (native : outboundSpec s body.length h p) (accepted : p ≠ 0)
    (small : body.length ≤ Decimal.limit) :
    blood s body.length h = p ∧ compiled s body.length h = some p ∧
    ResponseLength.read s h (ResponseLength.finish body.length p (send p body rest)) = some rest := by
  obtain ⟨bloodOK, cilOK, _⟩ := boundary s h body rest p native
  exact ⟨bloodOK, cilOK, ResponseLength.boundary s h body rest p native accepted small⟩

#print axioms wireBoundary
#print axioms boundary
#print axioms bloodAgreement
#print axioms csharpAgreement
end Outbound
