import UpgradeControl
import UpgradeIL
import QuotaBytes

namespace UpgradeQuotaIL
open UpgradeFields Upgrade
open StrictLine (Bytes)

-- Recognize exactly the empty-member path emitted by the pinned compiler.
-- Python resolves the field and exception tokens, checks the branch targets
-- and excludes incoming edges to this block. No fallback for unknown code.
structure Policy where
  reset : Bool
  limit : Nat
  deriving DecidableEq

def decode (entry field error body : List Nat) : Option Policy := do
  let reset ← if entry = [] then some false
    else if entry = [0x02, 0x16, 0x7d] ++ field then some true else none
  let limit ← body[21]?
  -- ldarg.0 twice, ldfld, ldc.i4.1, add, store via local 9, stfld.
  -- Compare the stored count with ldc.i4.s, ble to MoveNext, else throw.
  let pattern := [0x02, 0x02, 0x7b] ++ field ++ [0x17, 0x58, 0x13, 9, 0x11, 9, 0x7d] ++
    field ++ [0x11, 9, 0x1f, limit, 0x3e, 204, 0, 0, 0, 0x73] ++ error ++ [0x7a]
  if limit < 128 && field.length == 4 && error.length == 4 && body == pattern then
    some ⟨reset, limit⟩
  else none

def original := decode Original.entry Original.counter Original.error Original.body
def changed := decode Reset.entry Reset.counter Reset.error Reset.body

theorem decoded : original = some ⟨false, 16⟩ ∧ changed = some ⟨true, 16⟩ := by decide

-- Restrict the interpretation to reachable counts. From any used count
-- at most 16, the only comparison is on a value at most 17, safe in Int32.
def debit (limit used : Nat) : List Item → Option Nat
  | [] => some used
  | some _ :: xs => debit limit used xs
  | none :: xs => if used + 1 ≤ limit then debit limit (used + 1) xs else none

theorem counts (xs : List Item) (n : Nat) (h : n ≤ 16) :
    debit 16 (16 - n) xs = (charge n xs).map (16 - ·) := by
  induction xs generalizing n with
  | nil => simp [charge, debit]
  | cons x xs ih =>
    cases x with
    | some b => simpa only [charge, debit] using ih n h
    | none =>
      cases n with
      | zero => rfl
      | succ k =>
        have eq : 16 - (k + 1) + 1 = 16 - k := by omega
        rw [debit, eq, if_pos (by omega), charge, ih k (by omega)]

-- Use the reference byte classifier on both sides. Only the summary
-- lookup, counter policy and quota update come from the assembly.
def line (policy : Policy) (want : Protocol) (s : Nat × Nat) (raw : Bytes) : Option (Nat × Nat) := do
  let xs ← (parts 44 raw).mapM (classify want)
  let used ← debit policy.limit (if policy.reset then 0 else s.2) xs
  return (← UpgradeIL.scan s.1 xs, used)

def encode (s : Cursor) := (index s.1, 16 - s.2)

theorem many (want : Protocol) (lines : List Bytes) (s : Cursor) (ok : s.2 ≤ 16) :
    lines.foldlM (line ⟨false, 16⟩ want) (encode s) =
      ((lines.flatMap (parts 44)).foldlM (advance want) s).map encode := by
  induction lines generalizing s with
  | nil => rfl
  | cons raw rest ih =>
    rcases s with ⟨q, n⟩
    change n ≤ 16 at ok
    rw [List.foldlM_cons, List.flatMap_cons, List.foldlM_append, accumulate]
    unfold line
    cases parsed : (parts 44 raw).mapM (classify want) with
    | none => rfl
    | some xs =>
      by_cases h : xs.count none ≤ n
      · have more := ih (run step q xs, n - xs.count none) (by simp; omega)
        simpa [encode, counts xs n ok, charged, h, UpgradeIL.folded, line] using more
      · simp [encode, counts xs n ok, charged, h]

def evaluate (code : Option Policy) (want : Protocol) (lines : List Bytes) := do
  let policy ← code
  lines.foldlM (line policy want) (0, 0)

theorem agreement (want : Protocol) (lines : List Bytes) :
    evaluate original want lines = (UpgradeFields.scan want 16 lines).map encode := by
  unfold evaluate
  rw [decoded.1]
  exact many want lines (.noneYet, 16) (by decide)

open UpgradeControl in
theorem lostQuota :
    evaluate original chat [first, last] = none ∧
    evaluate changed chat [first, last] = some (1, 9) ∧
    evaluate changed chat [first ++ 44 :: last] = none := by decide

#print axioms decoded
#print axioms counts
#print axioms many
#print axioms agreement
#print axioms lostQuota
end UpgradeQuotaIL
