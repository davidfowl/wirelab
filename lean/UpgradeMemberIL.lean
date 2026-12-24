import UpgradeQuotaIL
import UpgradeMember
import MemberBytes

namespace UpgradeMemberIL
open StrictLine (Octet Bytes)
open UpgradeFields Upgrade
open UpgradeQuotaIL (encode)

-- The recognized Token body branches on Char.IsAsciiLetterOrDigit,
-- otherwise calls String.Contains on the literal from the assembly.
def valid (b : Octet) : Bool :=
  decide ((48 ≤ b.val ∧ b.val ≤ 57) ∨ (65 ≤ b.val ∧ b.val ≤ 90) ∨
    (97 ≤ b.val ∧ b.val ≤ 122)) || MemberBytes.punctuation.contains b.val

theorem alphabet (b : Octet) : valid b = decide (FieldWire.tchar b) := by
  simp [valid, FieldWire.tchar, MemberBytes.punctuation, Bool.or_assoc]

-- Only ldc.i4.4 (Ordinal) and ldc.i4.5 (OrdinalIgnoreCase) are admitted.
theorem modes : MemberBytes.original = (0x1b, 0x1b) ∧
    MemberBytes.changed = (0x1b, 0x1a) := by decide

def next (code : Nat × Nat) (limit : Nat) (want : Protocol) (s : Nat × Nat) (raw : Bytes) :
    Option (Nat × Nat) := do
  match ← UpgradeMember.member valid (code.1 == 0x1b) (code.2 == 0x1b) want raw with
  | none => if s.2 + 1 ≤ limit then some (s.1, s.2 + 1) else none
  | some hit => return (← UpgradeIL.lookup s.1 hit, s.2)

-- Unlike the earlier batch interpretation, the loop performs the lookup
-- immediately for each nonempty member. It stops at the first error.
theorem items (want : Protocol) (xs : List Bytes) (s : Cursor) (h : s.2 ≤ 16) :
    xs.foldlM (next MemberBytes.original 16 want) (encode s) =
      (xs.foldlM (advance want) s).map encode := by
  induction xs generalizing s with
  | nil => rfl
  | cons x xs ih =>
    rcases s with ⟨q, k⟩
    change k ≤ 16 at h
    rw [List.foldlM_cons, List.foldlM_cons]
    simp only [next, modes.1, Nat.reduceBEq, UpgradeMember.exact valid alphabet, advance]
    cases c : classify want x with
    | none => rfl
    | some item =>
      cases item with
      | some hit =>
        simpa [encode, UpgradeIL.transition, next, modes.1, UpgradeMember.exact valid alphabet, advance]
          using ih (step q hit, k) h
      | none =>
        cases k with
        | zero => rfl
        | succ k =>
          have inc : 15 - k + 1 = 16 - k := by omega
          have room : 16 - k ≤ 16 := by omega
          simpa [encode, inc, room, next, modes.1, UpgradeMember.exact valid alphabet, advance]
            using ih (q, k) (by simp; omega)

def runReader (code : Nat × Nat) (want : Protocol) (lines : List Bytes) := do
  let policy ← UpgradeQuotaIL.original
  if policy.reset then none else
    (lines.flatMap (parts 44)).foldlM (next code policy.limit want) (0, 0)

theorem agreement (want : Protocol) (lines : List Bytes) :
    runReader MemberBytes.original want lines = (UpgradeFields.scan want 16 lines).map encode := by
  unfold runReader
  rw [UpgradeQuotaIL.decoded.1]
  exact items want _ (.noneYet, 16) (by decide)

open UpgradeControl in
theorem sensitive :
    let mixed : List Bytes := [[32,67,104,65,116,47,65,98,9]]
    runReader MemberBytes.original chat mixed = some (1, 0) ∧
    runReader MemberBytes.changed chat mixed = some (2, 0) := by decide

#print axioms alphabet
#print axioms modes
#print axioms items
#print axioms agreement
#print axioms sensitive
end UpgradeMemberIL
