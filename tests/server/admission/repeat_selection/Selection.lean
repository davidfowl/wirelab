import Std

namespace RepeatSelection

-- One socket, no slot reuse. Both scans see a full listener with a waiter
-- and choose this slot. Assume the availability probes permit a CAS.
inductive State where
  | idle (mark : Nat)
  | busy
  | retiring
  | shutdown
  deriving DecidableEq

def claim (seen : Nat) (current : State) : State × Bool :=
  if current = .idle seen then (.retiring, true) else (current, false)

-- A positive read resumes to Busy even when the watcher won the CAS.
-- Only the worker observing cancellation ends input.
def resume (positive : Bool) (s : State) : State :=
  if positive then .busy else if s = .retiring then .shutdown else s

-- After a positive read, assume the GET completes successfully and the
-- worker publishes the next idle mark. Client verification of the reply
-- need not precede this publication.
def replyAndWait (fresh : Nat) (s : State) : State :=
  if s = .busy then .idle fresh else s

-- Reader first: the CAS sees the newer idle stamp. Watcher first: the
-- positive read resumes from Retiring and publishes the newer stamp.
def first (old fresh : Nat) (readerFirst : Bool) : State × Bool :=
  if readerFirst then claim old (replyAndWait fresh (resume true (.idle old)))
  else
    let result := claim old (.idle old)
    (replyAndWait fresh (resume true result.1), result.2)

theorem race (old fresh : Nat) (readerFirst : Bool) (newer : old < fresh) :
    first old fresh readerFirst = (.idle fresh, !readerFirst) := by
  cases readerFirst <;> simp [first, claim, replyAndWait, resume, Nat.ne_of_gt newer]

-- The second scan uses the published mark and its claim cancels the read.
def run (old scan fresh later : Nat) (readerFirst : Bool) : Option (Bool × Bool × State) :=
  if old + 100 ≤ scan ∧ scan ≤ fresh ∧ old < fresh ∧ fresh + 100 ≤ later then
    let a := first old fresh readerFirst
    let b := claim fresh a.1
    some (a.2, b.2, resume false b.1)
  else none

theorem accepted (old scan fresh later : Nat) (readerFirst : Bool) :
    run old scan fresh later readerFirst = some (!readerFirst, true, .shutdown) ↔
      old + 100 ≤ scan ∧ scan ≤ fresh ∧ old < fresh ∧ fresh + 100 ≤ later := by
  unfold run
  split
  · rename_i h
    simp [race old fresh readerFirst h.2.2.1, claim, resume, h]
  · rename_i h
    simp [h]

theorem distinctAges (old scan fresh later : Nat) (readerFirst : Bool)
    (valid : (run old scan fresh later readerFirst).isSome) :
    old < fresh ∧ 100 ≤ scan - old ∧ 100 ≤ later - fresh := by
  unfold run at valid
  split at valid
  · omega
  · simp at valid

-- For every admitted tuple of clock samples, observing the terminal
-- claim and shutdown cannot determine which first decision occurred.
-- This is a statement about the model's projections, not a claim that
-- a scheduler can realize both orders at the same absolute times.
theorem indistinguishable (old scan fresh later : Nat) (readerFirst : Bool)
    (valid : (run old scan fresh later readerFirst).isSome) :
    run old scan fresh later true = some (false, true, .shutdown) ∧
    run old scan fresh later false = some (true, true, .shutdown) := by
  unfold run at valid
  split at valid
  · rename_i h
    exact ⟨(accepted old scan fresh later true).mpr h, (accepted old scan fresh later false).mpr h⟩
  · simp at valid

-- Both scans are exactly at their own age floor.
theorem ambiguous :
    run 0 100 110 210 true = some (false, true, .shutdown) ∧
    run 0 100 110 210 false = some (true, true, .shutdown) := by decide

-- At 209 the old mark would pass again, but the fresh wait is only 99.
theorem tooYoung :
    0 + 100 ≤ 209 ∧ run 0 100 110 209 false = none ∧
    run 0 99 110 210 true = none := by decide

#print axioms indistinguishable
#print axioms distinctAges

end RepeatSelection
