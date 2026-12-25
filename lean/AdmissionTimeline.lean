import Std

namespace AdmissionTimeline

-- One waiting client and the slot which eventually accepts it (#114).
-- Connect can return to the client after the server observes the queue.
structure Trace where
  start : Nat
  connected : Nat
  queued : Nat
  retire : Nat
  release : Nat
  accept : Nat
  respond : Nat
  received : Nat

def Ordered (t : Trace) : Prop :=
  t.start ≤ t.connected ∧ t.connected ≤ t.received ∧
  t.start ≤ t.queued ∧ t.queued ≤ t.retire ∧ t.retire ≤ t.release ∧
  t.release ≤ t.accept ∧ t.accept ≤ t.respond ∧ t.respond ≤ t.received

-- Name the next marker at the deadline. An intermediate marker at the
-- deadline has completed. The target for the entire reply is strict.
inductive Cut where
  | onTime | queued | retire | release | accept | respond | received
  deriving DecidableEq

def classify (t : Trace) (limit : Nat) : Cut :=
  let due := t.start + limit
  if t.received < due then .onTime
  else if due < t.queued then .queued
  else if due < t.retire then .retire
  else if due < t.release then .release
  else if due < t.accept then .accept
  else if due < t.respond then .respond
  else .received

-- Independent elapsed-time intervals. The order hypothesis ensures all
-- subtractions are exact, even for simultaneous events.
def interval (t : Trace) (limit : Nat) : Cut → Prop
  | .onTime => t.received - t.start < limit
  | .queued => limit < t.queued - t.start
  | .retire => t.queued - t.start ≤ limit ∧ limit < t.retire - t.start
  | .release => t.retire - t.start ≤ limit ∧ limit < t.release - t.start
  | .accept => t.release - t.start ≤ limit ∧ limit < t.accept - t.start
  | .respond => t.accept - t.start ≤ limit ∧ limit < t.respond - t.start
  | .received => t.respond - t.start ≤ limit ∧ limit ≤ t.received - t.start

private theorem branch (p : Prop) [Decidable p] (x y z : Cut) :
    (if p then x else y) = z ↔ (p ∧ x = z) ∨ (¬p ∧ y = z) := by
  by_cases h : p <;> simp [h]

theorem agreement {t : Trace} (ordered : Ordered t) (limit : Nat) (c : Cut) :
    classify t limit = c ↔ interval t limit c := by
  unfold Ordered at ordered
  cases c <;> simp [classify, interval, branch] <;> omega

theorem releaseAtDeadline {t : Trace} (ordered : Ordered t) (limit : Nat)
    (tie : t.release = t.start + limit) (waiting : t.release < t.accept) :
    classify t limit = .accept := by
  rw [agreement ordered, interval]
  omega

theorem receivedAtDeadline {t : Trace} (ordered : Ordered t) (limit : Nat)
    (tie : t.received = t.start + limit) : classify t limit = .received := by
  rw [agreement ordered, interval]
  unfold Ordered at ordered
  omega

-- Two runs share the client timestamps and even the same server accept.
-- At tick five the old slot can still be held or already be free.
theorem needRelease :
    ¬ ∃ decideCut : Nat → Nat → Nat → Nat → Nat → Cut,
      ∀ (t : Trace) (limit : Nat), Ordered t → 0 < limit →
        decideCut t.start t.connected t.received t.accept limit = classify t limit := by
  rintro ⟨decideCut, correct⟩
  have held : decideCut 0 1 9 7 5 = .release :=
    correct ⟨0, 1, 2, 3, 6, 7, 8, 9⟩ 5 (by simp [Ordered]) (by decide)
  have free : decideCut 0 1 9 7 5 = .accept :=
    correct ⟨0, 1, 2, 3, 4, 7, 8, 9⟩ 5 (by simp [Ordered]) (by decide)
  cases held.symm.trans free

#print axioms agreement
#print axioms releaseAtDeadline
#print axioms receivedAtDeadline
#print axioms needRelease
end AdmissionTimeline
