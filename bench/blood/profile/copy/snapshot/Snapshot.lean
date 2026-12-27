import Std

namespace Snapshot

/-!
A GET selects one immutable value under the store lock. A later PUT
publishes a new current value. The selected bytes must stay alive through
every accepted prefix. We assume this lifetime and the ordered prefix
contract modeled in lean/VectoredWrite.lean, including a write spanning
the head and body. No assumptions about segmentation or eventual progress.

This model does not verify Blood ownership, the mutex, socket behavior,
or that compiled code retains the selected reference.
-/

abbrev Bytes := List UInt8

-- Indices track the current store value, bytes still owed and bytes accepted.
inductive History (head selected : Bytes) : Bytes → Bytes → Bytes → Prop where
  | select : History head selected selected (head ++ selected) []
  | put (value : Bytes) : History head selected current owed sent →
      History head selected value owed sent
  | write : History head selected current (chunk ++ rest) sent →
      History head selected current rest (sent ++ chunk)

-- Even an empty accepted chunk leaves the same obligation. PUTs can
-- intervene before the first byte, between writes or after completion.
theorem retained (h : History head selected current owed sent) :
    sent ++ owed = head ++ selected := by
  induction h with
  | select => rfl
  | put _ _ ih => exact ih
  | write _ ih => rw [List.append_assoc, ih]

theorem complete (h : History head selected current [] sent) :
    sent = head ++ selected := by
  simpa only [List.append_nil] using retained h

-- Re-reading the key after a short write can splice two equal-sized
-- bodies together. The length still matches and neither value was sent.
example :
    let old : Bytes := [1, 2]
    let fresh : Bytes := [3, 4]
    let mixed := old.take 1 ++ fresh.drop 1
    mixed.length = old.length ∧ old.length = fresh.length ∧
      mixed ≠ old ∧ mixed ≠ fresh := by decide

#print axioms retained
#print axioms complete

end Snapshot
