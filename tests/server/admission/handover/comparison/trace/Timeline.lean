import Std

namespace Timeline

-- Both processes must use comparable monotonic timestamps and refer to
-- the same reuse attempt. A local write can finish before or after delivery.
structure Clocks where
  due : Nat
  writeStart : Nat
  writeEnd : Nat
  decision : Nat
  shutdown : Nat

def ordered (c : Clocks) : Prop :=
  c.due ≤ c.writeStart ∧ c.writeStart ≤ c.writeEnd ∧ c.decision ≤ c.shutdown

-- Delivery means first bytes at the peer. Receipt means the worker read
-- them. Neither event is required, and neither implies an HTTP reply.
def possible (c : Clocks) (delivery receipt : Option Nat) : Prop :=
  ordered c ∧
  (∀ d, delivery = some d → c.writeStart ≤ d) ∧
  (∀ r, receipt = some r → ∃ d, delivery = some d ∧ d ≤ r)

-- The second case locates the decision during client lateness without
-- attributing the delay to a particular thread or scheduler.
theorem classify (c : Clocks) (h : ordered c) :
    c.decision < c.writeStart ↔
      c.decision < c.due ∨ (c.due ≤ c.decision ∧ c.decision < c.writeStart) := by
  unfold ordered at h
  omega

theorem beforeWrite (c : Clocks) (delivery receipt : Option Nat)
    (h : possible c delivery receipt) (early : c.decision < c.writeStart) :
    (∀ d, delivery = some d → c.decision < d) ∧
    (∀ r, receipt = some r → c.decision < r) := by
  obtain ⟨_, sent, read⟩ := h
  constructor
  · exact fun d hd => Nat.lt_of_lt_of_le early (sent d hd)
  · intro r hr
    obtain ⟨d, hd, order⟩ := read r hr
    exact Nat.lt_of_lt_of_le early (Nat.le_trans (sent d hd) order)

-- Identical observed clocks and no worker read. Delivery on either
-- side of retirement fits, even with the write already finished.
def sample : Clocks :=
  { due := 10, writeStart := 12, writeEnd := 13, decision := 16, shutdown := 20 }

theorem ambiguous :
    sample.writeEnd < sample.decision ∧
    possible sample (some 14) none ∧ 14 < sample.decision ∧
    possible sample (some 18) none ∧ sample.decision < 18 := by
  simp [possible, ordered, sample]

end Timeline
