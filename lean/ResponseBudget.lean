import CapacitySpec
import CapacityBytes
import OutboundIL
import Sections

namespace ResponseBudget

-- Local limits from spec/SECTIONS.md. Count occurrences before combining.
-- Each width below excludes the CRLF. Both orders of Connection and the
-- application fields are covered by the permutation in exact.
def generated (close length : Bool) (size : Nat) : List Nat :=
  [35] ++ (if close then [17] else []) ++
    (if length then [16 + (ResponseLength.digits size).length] else [])

def slots (close length : Bool) : Nat :=
  100 - (generated close length 0).length

theorem unique (close length : Bool) (result : Nat) :
    capacitySpec close length result ↔ result = slots close length := by
  cases close <;> cases length <;> simp [capacitySpec, slots, generated]

-- Full Release CIL template. ldc.i4.s, then two sequences of ldarg,
-- ldc.i4.0, cgt.un, sub, followed by ret. Require a positive signed
-- immediate large enough that both subtractions stay in range.
def cil (close length : Bool) : Option Nat := do
  let n ← CapacityBytes.cil[1]?
  guard (CapacityBytes.cil == [31,n,2,22,254,3,89,3,22,254,3,89,42])
  guard (2 ≤ n ∧ n < 128)
  return n - close.toNat - length.toNat

-- The matched Blood helper uses three sub nuw instructions. Dropping
-- below zero must fail the model instead of silently saturating at zero.
def blood (close length : Bool) : Option Nat := do
  let a := CapacityBytes.date
  let b := if close then CapacityBytes.connection else 0
  let c := if length then CapacityBytes.length else 0
  guard (a + b + c ≤ CapacityBytes.maximum)
  return CapacityBytes.maximum - a - b - c

theorem cilAgreement (close length : Bool) : cil close length = some (slots close length) := by
  cases close <;> cases length <;> decide

theorem bloodAgreement (close length : Bool) : blood close length = some (slots close length) := by
  cases close <;> cases length <;> decide

-- The writer measures a completed head, including the status line
-- and final CRLF. The independent receiver charges fields incrementally.
def headBytes (status : Nat) (widths : List Nat) :=
  (if status = 200 then 17 else 15) + widths.sum + 2 * widths.length + 2

def receiver (status : Nat) (widths : List Nat) :=
  Sections.finish (Sections.feed
    (some ⟨65536 - (if status = 200 then 17 else 15), 100⟩) widths)

theorem exact (status size : Nat) (close length : Bool) (cap : Nat)
    (extra wire : List Nat) (native : capacitySpec close length cap)
    (order : wire.Perm (generated close length size ++ extra)) :
    cil close length = some cap ∧ blood close length = some cap ∧
    (receiver status wire = true ↔
      extra.length ≤ cap ∧ (∀ width ∈ wire, width ≤ 8192) ∧ headBytes status wire ≤ 65536) := by
  have eq := (unique close length cap).mp native
  rw [eq, cilAgreement, bloodAgreement]
  have count := order.length_eq
  rw [List.length_append] at count
  have slotsEq : slots close length + (generated close length size).length = 100 := by
    cases close <;> cases length <;> rfl
  simp only [true_and, receiver, Sections.exactCharge, Sections.fits, headBytes]
  split <;> constructor <;> rintro ⟨a,b,c⟩ <;> exact ⟨by first | assumption | omega,
    by first | assumption | omega, by omega⟩

-- Connect the choice to emit Content-Length to both count reservation
-- and the bytes decoded from the last field. No result is assumed for a
-- rejected plan. Header widths are supplied by the caller of this theorem.
theorem accepted (status plan cap : Nat) (head close : Bool)
    (body suffix : List UInt8) (extra wire : List Nat)
    (native : outboundSpec status body.length head plan) (ok : plan ≠ 0)
    (small : body.length ≤ Decimal.limit)
    (reservation : capacitySpec close (decide (plan ≥ 2)) cap)
    (order : wire.Perm (generated close (decide (plan ≥ 2)) body.length ++ extra))
    (count : extra.length ≤ cap) (lines : ∀ w ∈ wire, w ≤ 8192)
    (bytes : headBytes status wire ≤ 65536) :
    receiver status wire = true ∧
    ResponseLength.read status head
      (ResponseLength.finish body.length plan (Outbound.send plan body suffix)) = some suffix := by
  have limit := exact status body.length close _ cap extra wire reservation order
  have frame := Outbound.wireBoundary status head body suffix plan native ok small
  exact ⟨limit.2.2.mpr ⟨count,lines,bytes⟩, frame.2.2⟩

#print axioms accepted
#print axioms unique
#print axioms exact
#print axioms cilAgreement
#print axioms bloodAgreement
end ResponseBudget
