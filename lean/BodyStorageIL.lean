import BodyStorage
import StorageBytes

namespace BodyStorageIL
open BodyStorage

-- Whole .NET 11 method for nonnegative Int32 arguments. Both ble.s tests
-- are signed. Offset 2 jumps to false at 24 for declared <= received.
-- Offset 10 jumps to true at 22 for declared <= 8192. The fallthrough
-- computes !(declared > multiplier * received) via mul, cgt and ceq.
def decode (code : List Nat) : Option Nat := do
  let op ← code[13]?
  guard (op = 0x18 ∨ op = 0x19)
  guard (code == [3, 2, 0x31, 20, 3, 0x20, 0, 32, 0, 0, 0x31, 10, 3, op,
                  2, 0x5a, 0xfe, 2, 0x16, 0xfe, 1, 0x2a, 0x17, 0x2a, 0x16, 0x2a])
  return op - 0x16

def accepts (multiplier received declared : Nat) : Prop :=
  if declared ≤ received then False
  else if declared ≤ 8192 then True
  else ¬ declared > multiplier * received

def Agreement (code : List Nat) : Prop :=
  ∃ k, decode code = some k ∧
    ∀ received declared : Nat, received ≤ 16777216 → declared ≤ 16777216 →
      k * received ≤ 2147483647 ∧
      (accepts k received declared ↔ MayOwn 8192 received declared)

theorem refines : Agreement StorageBytes.original := by
  refine ⟨2, by decide, ?_⟩
  intro received declared hr hd
  constructor
  · omega
  unfold accepts MayOwn
  split
  · simp only [false_iff]
    omega
  · split
    · simp only [true_iff]
      omega
    · omega

-- A multiplier of three authorizes 24 KiB after only one 8 KiB block.
theorem control : ¬Agreement StorageBytes.mutated := by
  rintro ⟨k, dec, ok⟩
  have m : decode StorageBytes.mutated = some 3 := by decide
  rw [m] at dec
  cases dec
  have bad := (ok 8192 24576 (by decide) (by decide)).2
  simp [accepts, MayOwn] at bad

#print axioms refines
#print axioms control
end BodyStorageIL
