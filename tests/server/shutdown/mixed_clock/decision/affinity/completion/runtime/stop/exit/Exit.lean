import Std

namespace Exit

-- Absolute monotonic nanoseconds on the same clock. Start is the portable
-- stop origin. Cancel is just before forwarding lifetime.Cancel, transport
-- the first marker after the paused write await, disposed after buffer
-- disposal, closed after Serve closes the socket, released after idle and
-- address release, listener the first marker after the listener await.
-- These intervals include scheduling and marker costs. They end at listener,
-- before any further reporting delay can affect the portable verdict.
def deadline (start : Nat) := 2000000000 + start

abbrev Ordered (start cancel transport disposed closed released listener : Nat) :=
  start ≤ cancel ∧ cancel ≤ transport ∧ transport ≤ disposed ∧
  disposed ≤ closed ∧ closed ≤ released ∧ released ≤ listener

-- Measure the intersection of [a,b) with [d,∞). Equal markers contribute zero.
def late (d a b : Nat) := b - max d a

def parts (start cancel transport disposed closed released listener : Nat) : List Nat :=
  let d := deadline start
  [late d start cancel, late d cancel transport, late d transport disposed,
   late d disposed closed, late d closed released, late d released listener]

-- Splitting at any intermediate marker covers the same late instants exactly
-- once. A marker at the deadline belongs only to the following interval.
theorem split (d a b c t : Nat) (ab : a ≤ b) (bc : b ≤ c) :
    ((max d a ≤ t ∧ t < c) ↔ (max d a ≤ t ∧ t < b) ∨ (max d b ≤ t ∧ t < c)) ∧
    ¬ ((max d a ≤ t ∧ t < b) ∧ (max d b ≤ t ∧ t < c)) := by
  omega

private theorem combine {a b c : Nat} (d : Nat) (ab : a ≤ b) (bc : b ≤ c) :
    late d a b + late d b c = late d a c := by
  unfold late
  omega

theorem partition (start cancel transport disposed closed released listener : Nat)
    (h : Ordered start cancel transport disposed closed released listener) :
    (parts start cancel transport disposed closed released listener).sum =
      listener - deadline start := by
  obtain ⟨h₁, h₂, h₃, h₄, h₅, h₆⟩ := h
  simp only [parts, List.sum_cons, List.sum_nil, Nat.add_zero]
  rw [combine _ h₅ h₆, combine _ h₄ (by omega), combine _ h₃ (by omega),
      combine _ h₂ (by omega), combine _ h₁ (by omega)]
  unfold late deadline
  rw [Nat.max_eq_left (Nat.le_add_left _ _)]

-- No ordering of callback exit or writer report is assumed. Neither marks
-- slot release. The final interval can still add time after that release.
theorem slot (start cancel transport disposed closed released listener : Nat)
    (h : Ordered start cancel transport disposed closed released listener)
    (closedBy : closed ≤ deadline start) (overdue : deadline start < released) :
    cancel ≤ deadline start ∧
    parts start cancel transport disposed closed released listener =
      [0, 0, 0, 0, released - deadline start, listener - released] := by
  obtain ⟨_, h₂, h₃, h₄, _, _⟩ := h
  have disposedBy := Nat.le_trans h₄ closedBy
  have transportBy := Nat.le_trans h₃ disposedBy
  have cancelBy := Nat.le_trans h₂ transportBy
  have early {a b : Nat} (hb : b ≤ deadline start) : late (deadline start) a b = 0 :=
    Nat.sub_eq_zero_of_le (Nat.le_trans hb (Nat.le_max_left _ _))
  refine ⟨cancelBy, ?_⟩
  simp only [parts, early cancelBy, early transportBy, early disposedBy, early closedBy]
  simp only [late, Nat.max_eq_left closedBy, Nat.max_eq_right (Nat.le_of_lt overdue)]

end Exit

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [start, cancel, transport, disposed, closed, released, listener] :=
      (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected start,cancel,transport,disposed,closed,released,listener")
    unless Exit.Ordered start cancel transport disposed closed released listener do
      throw (IO.userError "unordered listener exit markers")
    let values := Exit.parts start cancel transport disposed closed released listener
    IO.println (String.intercalate " " (values.map toString))
