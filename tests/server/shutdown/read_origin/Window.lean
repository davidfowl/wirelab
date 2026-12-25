import Std

namespace ReadOrigin

-- #160. Integer nanoseconds on one monotonic clock. One unfinished
-- application read, with neither peer EOF nor another cancellation source.
-- The first request send precedes arming the body timer. The observer
-- receives "reading" after arming, and samples paused at that checkpoint.
-- Progress and graceful stop do not restart the 1000 ms body budget.
abbrev ms : Nat := 1000000

structure Observer where
  sent : Nat
  paused : Nat
  observed : Nat  -- observer sees the failure signal

-- The lower guard ends 50 ms before the earliest nominal deadline.
-- The upper check times the observed "failed" line from a different origin.
def lower (o : Observer) := o.sent + 950 * ms
def upper (o : Observer) := o.paused + 1350 * ms

-- These are ordering assumptions about the selected read, not a model
-- of the CLR timer or pipe. A catch sample is an upper bound on loss.
-- Use a completed line delivery to a relay for "reported", or an actual
-- publication instant. A stamp before writing is insufficient.
def history (o : Observer) (arm loss caught reported : Nat) : Prop :=
  o.sent ≤ arm ∧ arm ≤ o.paused ∧ arm ≤ loss ∧
  loss ≤ caught ∧ caught ≤ reported ∧ reported ≤ o.observed

-- Pause the observer across the lower guard. Arm 10 ms after send and
-- observe "reading" at 20 ms. Both signals are pending when the observer
-- wakes at 1100 ms. The late wake is inconclusive even though it precedes
-- the upper threshold. Merely seeing readiness then cannot date the loss.
theorem ambiguous :
    let o : Observer := ⟨0, 20 * ms, 1100 * ms⟩
    let arm := 10 * ms
    let early := arm + 750 * ms
    let due := arm + 1000 * ms
    history o arm early early early ∧ history o arm due due due ∧
    early < lower o ∧ lower o < due ∧ due ≤ o.observed ∧
    o.observed < upper o := by
  unfold history lower upper
  decide

-- Even granting the observer the exact arm time cannot resolve the two
-- histories. The predicate allows the same observer to run at other times.
theorem noClassifier :
    ¬ ∃ early : Observer → Nat → Bool, ∀ o arm loss caught reported,
        history o arm loss caught reported →
        (early o arm = true ↔ loss < arm + 950 * ms) := by
  rintro ⟨early, classify⟩
  have a := ambiguous
  dsimp only at a
  have yes := (classify _ _ _ _ _ a.1).mpr (by decide)
  have no := (classify _ _ _ _ _ a.2.1).mp yes
  exact (by decide : ¬ (10 * ms + 1000 * ms < 10 * ms + 950 * ms)) no

-- The lower arm stamp can be sent itself, or a tighter bound logged
-- before arming. If even the catch is early, so was the cancellation.
theorem earlyLoss {o : Observer} {before arm loss caught reported : Nat}
    (h : history o arm loss caught reported) (bound : before ≤ arm)
    (early : caught < before + 950 * ms) :
    loss + 50 * ms < arm + 1000 * ms := by
  unfold history at h
  omega

-- A missed upper bound with a timely catch proves a post-catch gap.
-- That gap includes application cleanup and host reporting. It need not
-- all be observer delay, and a late catch cannot exclude early loss.
theorem afterCatch {o : Observer} {arm loss caught reported : Nat}
    (h : history o arm loss caught reported)
    (timely : caught < upper o) (overrun : upper o ≤ o.observed) :
    loss < upper o ∧ 0 < o.observed - caught ∧
    o.observed - caught = (reported - caught) + (o.observed - reported) := by
  unfold history at h
  omega

-- In the suspended observer control a known wake after the threshold
-- forces an overrun even if the host caught cancellation before that
-- threshold. The observer cannot finish before it resumes.
theorem delayedObserver {o : Observer} {caught wake : Nat}
    (timely : caught < upper o) (late : upper o ≤ wake)
    (order : wake ≤ o.observed) :
    caught < wake ∧ 1350 * ms ≤ o.observed - o.paused := by
  unfold upper at *
  omega

-- A separate relay witnessing the full line before the upper bound
-- places the overrun after publication. This does not identify a cause.
theorem lateObservation {o : Observer} {arm loss caught reported : Nat}
    (h : history o arm loss caught reported)
    (ready : reported < upper o) (overrun : upper o ≤ o.observed) :
    caught < upper o ∧ o.observed - upper o < o.observed - reported := by
  unfold history at h
  omega

#print axioms ambiguous
#print axioms noClassifier
#print axioms earlyLoss
#print axioms afterCatch
#print axioms delayedObserver
#print axioms lateObservation
end ReadOrigin
