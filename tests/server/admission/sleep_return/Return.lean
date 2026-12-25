import Std

namespace SleepReturn

-- #171. Natural nanoseconds on one monotonic clock. The probe must
-- preserve sample order and use the recorded absolute sleep deadline.
-- The marker is a native sample after the wait, not the kernel wakeup.
-- The last interval also includes any native work and scheduling delays.
abbrev requested : Nat := 30000000
abbrev threshold : Nat := 100000000

-- Three disjoint cases: native duration suffices, including entry cost
-- suffices, or only the full Python interval suffices. Equality is
-- assigned to the endpoint at which the threshold is already reached.
def crossed (before entry marker after : Nat) : Prop :=
  threshold ≤ marker - entry ∨
  (marker - entry < threshold ∧ threshold ≤ marker - before) ∨
  (marker - before < threshold ∧ threshold ≤ after - before)

theorem checked (before entry deadline marker after : Nat)
    (be : before ≤ entry) (exactWait : deadline = entry + requested)
    (dm : deadline ≤ marker) (ma : marker ≤ after) :
    after - before = (entry - before) + requested + (marker - deadline) + (after - marker) ∧
    after - before - requested = (entry - before) + (marker - deadline) + (after - marker) ∧
    (after - before = requested ↔ before = entry ∧ deadline = marker ∧ marker = after) ∧
    (threshold ≤ after - before ↔ crossed before entry marker after) ∧
    (threshold ≤ marker - entry ↔ 70000000 ≤ marker - deadline) ∧
    (threshold ≤ after - before → marker - before < threshold →
      0 < threshold - (marker - before) ∧ threshold - (marker - before) ≤ after - marker) := by
  unfold crossed threshold
  unfold requested at *
  omega

-- Equal Python samples and even equal entry/deadline samples can hide
-- opposite classifications. With a punctual marker all 120 extra ms
-- come afterwards. With a late marker they all precede the sample.
theorem ambiguous :
    let before := 0
    let entry := 0
    let deadline := 30000000
    let after := 150000000
    ∃ early late,
      before ≤ entry ∧ deadline = entry + requested ∧
      deadline ≤ early ∧ early ≤ after ∧ deadline ≤ late ∧ late ≤ after ∧
      early - entry < threshold ∧ threshold ≤ late - entry ∧
      after - early = 120000000 ∧ late - deadline = 120000000 := by
  exact ⟨30000000, 150000000, by decide⟩

-- Include the exact threshold and the exact requested duration.
example : 100000000 - 0 ≥ threshold ∧ 100000000 - requested = 70000000 := by decide
example : 30000000 - 0 = requested ∧ 30000000 - requested = 0 := by decide

#print axioms checked
#print axioms ambiguous
end SleepReturn
