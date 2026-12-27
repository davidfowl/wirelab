-- The portable observer sees the wait and check instants relative to stop.
-- Assume an ordered single report on one monotonic timeline, in ms.
namespace SingleReader

structure Trace where
  waitStart : Nat
  callback : Nat
  caught : Nat
  printing : Nat
  received : Nat
  checked : Nat

def Ordered (t : Trace) : Prop :=
  950 ≤ t.waitStart ∧ t.waitStart ≤ t.received ∧ 950 ≤ t.callback ∧
  t.callback ≤ t.caught ∧ t.caught ≤ t.printing ∧
  t.printing ≤ t.received ∧ t.received ≤ t.checked

def visible (t : Trace) := (t.waitStart, t.checked)
def Pass (t : Trace) : Prop := t.checked < 1350

theorem boundary (t : Trace) (h : t.checked = 1350) : ¬ Pass t := by
  unfold Pass
  omega

theorem earlyReceipt (t : Trace) (h : Ordered t) (r : t.received < 1350) :
    t.caught < 1350 := by
  unfold Ordered at h
  omega

theorem lateCallback (t : Trace) (h : Ordered t) (c : 1350 ≤ t.callback) :
    1350 ≤ t.caught ∧ ¬ Pass t := by
  unfold Ordered at h
  unfold Pass
  omega

-- Even exact portable offsets cannot decide whether the catch was late.
theorem ambiguous : ∃ a b : Trace, Ordered a ∧ Ordered b ∧ visible a = visible b ∧
    ¬ Pass a ∧ ¬ Pass b ∧ a.received < 1350 ∧ 1350 ≤ b.callback ∧
    a.caught < 1350 ∧ 1350 ≤ b.caught := by
  refine ⟨⟨950, 1000, 1005, 1010, 1012, 1450⟩, ⟨950, 1400, 1405, 1410, 1412, 1450⟩, ?_⟩
  simp [Ordered, visible, Pass]

#print axioms boundary
#print axioms earlyReceipt
#print axioms lateCallback
#print axioms ambiguous
end SingleReader
