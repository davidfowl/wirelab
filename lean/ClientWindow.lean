import ClientBoundary

namespace ClientWindow
open ClientBoundary Outstanding

-- A single outstanding request, no handoff. The lengths count wire bytes.
-- For a close-delimited message, the final read is followed by clean EOF.
abbrev Gate := Bool → Nat → Bool

def Refines (gate : Gate) : Prop :=
  ∀ closing buffered, gate closing buffered = true ↔ closing = false ∧ buffered = 0

-- Every byte returned by the transport is still accounted for, even if
-- the parser reset its input cursor several times during the response.
def finish (gate : Gate) (m : Mode) (h f : Nat) (reads : List Nat) : Bool :=
  remaining (needed m h f) reads == 0 &&
    gate (m != .persistent) (reads.sum - (h + f))

-- Knowing that the parser reached the boundary gives only the lower
-- bound. A caller who discards read-ahead loses the upper bound.
theorem exact {gate : Gate} (ok : Refines gate) (m : Mode) (h f : Nat) (reads : List Nat) :
    finish gate m h f reads = true ↔ m = .persistent ∧ reads.sum = h + f := by
  unfold Refines at ok
  cases m <;> simp [finish, segmented, needed, ok] <;> omega

-- Compare with the queue through the client's actual sequence of
-- informational replies. No informational response discharges the GET.
theorem queue {gate : Gate} (ok : Refines gate) (m : Mode) (h f : Nat)
    (reads : List Nat) (interim : Nat) :
    finish gate m h f reads = true ↔ ClientReuse.CanSend 1
      (List.replicate interim Event.info ++ [classify m h f (reads.sum - (h + f)) reads]) := by
  induction interim with
  | zero =>
    rw [List.replicate_zero, List.nil_append, exact ok, reuse]
    constructor <;> rintro ⟨a, b⟩
    · exact ⟨by omega, a, by omega⟩
    · exact ⟨b.1, by have := b.2; omega⟩
  | succ n ih =>
    rw [List.replicate_succ, List.cons_append]
    exact ih

-- This deliberately drops the buffer count. Even a correct gate cannot
-- save a caller that supplies zero after fetching a single extra byte.
theorem lostByte {gate : Gate} (ok : Refines gate) (h f : Nat) :
    gate false 0 = true ∧ finish gate .persistent h f [h, f + 1] = false := by
  constructor
  · exact (ok false 0).mpr ⟨rfl, rfl⟩
  · simp [← Bool.not_eq_true, exact ok]

-- A reader may rotate its buffer only after the previous block has been
-- consumed. The read list is newest first. Advancing covers both bulk
-- payload copies and single bytes such as the LF ending a trailer section.
inductive Cursor : List Nat → Nat → Nat → Nat → Prop where
  | empty : Cursor [] 0 0 0
  | refill {reads used last} (old : Cursor reads used last last) (size : Nat) :
      Cursor (size :: reads) used 0 size
  | advance {reads used pos limit n} (old : Cursor reads used pos limit)
      (fits : pos + n ≤ limit) : Cursor reads (used + n) (pos + n) limit

theorem accounted {reads used pos limit} (state : Cursor reads used pos limit) :
    pos ≤ limit ∧ used + (limit - pos) = reads.sum := by
  induction state with
  | empty => simp
  | refill _ _ ih => rw [List.sum_cons] <;> omega
  | advance _ _ ih => omega

-- Apply only after consuming a complete self-delimited response.
-- The cursor proof rules out subtraction underflow, even across refills.
theorem caller {gate : Gate} (ok : Refines gate) {reads pos limit h f}
    (state : Cursor reads (h + f) pos limit) (closing : Bool) :
    gate closing (limit - pos) = true ↔ closing = false ∧ reads.sum = h + f := by
  have balance := accounted state
  rw [ok, ← balance.2]
  simp

#print axioms accounted
#print axioms caller
#print axioms exact
#print axioms queue
#print axioms lostByte
end ClientWindow
