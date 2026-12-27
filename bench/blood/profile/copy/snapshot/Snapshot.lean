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

-- At a stop in the body, the accepted bytes have to be a prefix of
-- the selected value. This concerns one exchange, prior to any reuse.
theorem interrupted (h : History head selected current owed sent)
    (inBody : head.length ≤ sent.length)
    (short : sent.length < head.length + selected.length) :
    sent = head ++ selected.take (sent.length - head.length) ∧ owed ≠ [] := by
  have eq := retained h
  constructor
  · have part := congrArg (List.take sent.length) eq
    rw [List.take_append_of_le_length (Nat.le_refl sent.length),
      List.take_length, List.take_append_eq_append_take, List.take_of_length_le inBody] at part
    exact part
  · intro empty
    have lengths := congrArg List.length eq
    simp only [empty, List.append_nil, List.length_append] at lengths
    omega

-- At the TX sample, accepted body bytes partition into acknowledged
-- and outstanding. Assume the former have reached the paused client by
-- the later RX sample. Queue counters can count the same byte twice.
theorem handoffBound (accepted acked tx consumed unread size : Nat)
    (outstanding : accepted ≤ acked + tx)
    (delivered : acked ≤ consumed + unread)
    (gap : consumed + tx + unread < size) :
    accepted < size := by omega

#print axioms interrupted
#print axioms handoffBound

#print axioms retained
#print axioms complete

end Snapshot
