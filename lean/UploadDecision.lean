import UploadPolicy
import UploadBytes

namespace UploadDecision
open UploadPolicy

-- The Rattle compiler checks the implementation against these translated
-- implications. Require existence and uniqueness even for an idle writer.
theorem rattleAgreement (status result : Nat) (writing : Bool)
    (lo : 100 ≤ status) (hi : status ≤ 599) :
    uploadSpec status writing result ↔ result =
      (if writing = true ∧ (status / 100 = 4 ∨ status / 100 = 5) then 1 else 0) := by
  cases writing <;> by_cases h : status / 100 = 4 ∨ status / 100 = 5 <;>
    simp [uploadSpec, h] <;> omega

-- Whole Release method. ldarg.1 / brfalse.s to ldc.i4.0, ret.
-- Otherwise ldarg.0 / ldc.i4 / clt / ldc.i4.0 / ceq / ret.
-- Decode a nonnegative little-endian Int32. Both operands are positive
-- or zero here, so signed clt agrees with natural number comparison.
def decode : List Nat → Option Nat
  | [3, 0x2c, 12, 2, 0x20, a, b, c, d, 0xfe, 4, 0x16, 0xfe, 1, 0x2a, 0x16, 0x2a] =>
    if a < 256 ∧ b < 256 ∧ c < 256 ∧ d < 128
    then some (a + 256 * (b + 256 * (c + 256 * d))) else none
  | _ => none

def cil : Stop := fun status writing =>
  match decode UploadBytes.cil with
  | some n => if writing then !(decide (status < n)) else false
  | none => false

-- Matched LLVM blocks bb_0 (writing), bb_2 (icmp uge i64), bb_4
-- (true) and bb_1 (false), with a common return through bb_6.
def blood : Stop := fun status writing =>
  writing && decide (UploadBytes.limit ≤ status)

theorem cilAgreement : Refines cil := by
  have code : decode UploadBytes.cil = some 400 := by decide
  intro status writing lo hi
  cases writing <;> simp [cil, code] <;> omega

theorem bloodAgreement : Refines blood := by
  intro status writing lo hi
  cases writing <;> simp [blood, UploadBytes.limit] <;> omega

#print axioms rattleAgreement
#print axioms cilAgreement
#print axioms bloodAgreement
end UploadDecision
