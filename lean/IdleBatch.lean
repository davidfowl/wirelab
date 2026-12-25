import Std

namespace IdleBatch

-- #145. A local limit on displacement for one queued client. RFC 9112
-- §9.5 permits an idle close and does not prescribe this batch size.
def batch (eligible : Nat) : Nat :=
  if eligible = 0 then 0 else min 32 (max 1 (eligible / 8))

def ready (pending closing : Nat) : Prop := pending = 0 ∧ closing = 0

-- The three indices count unresolved claims, confirmed idle cancellations
-- during teardown, and published vacancies. Each scan can see a different
-- eligible count and claim fewer readers than its limit. A positive read
-- removes a claim. Cancellation keeps it charged through release.
inductive Run (slots : Nat) (guard : Nat → Nat → Prop) : Nat → Nat → Nat → Prop where
  | start : Run slots guard 0 0 0
  | scan {p c eligible selected} :
      Run slots guard p c 0 → guard p c →
      p + c + eligible ≤ slots → selected ≤ batch eligible →
      Run slots guard (p + selected) c 0
  | data {p c v} : Run slots guard (p + 1) c v → Run slots guard p c v
  | cancel {p c v} : Run slots guard (p + 1) c v → Run slots guard p (c + 1) v
  | release {p c v} : Run slots guard p (c + 1) v → Run slots guard p c (v + 1)

-- Every finite prefix, even if all pending reads eventually cancel.
-- Publishing a vacancy prevents another scan for this same arrival.
-- This assumes the watcher sees a mark or the vacancy during release.
-- Memory ordering, peer identity and eventual admission are outside the proof.
theorem oneArrival {slots p c v} (run : Run slots ready p c v) :
    p + c + v ≤ max 1 (slots / 8) ∧ p + c + v ≤ 32 := by
  induction run with
  | start => exact ⟨Nat.zero_le _, Nat.zero_le _⟩
  | @scan p c eligible selected _ clear fits size _ =>
    obtain ⟨rfl, rfl⟩ := clear
    simp only [Nat.zero_add, Nat.add_zero] at fits ⊢
    unfold batch at size
    split at size
    · exact ⟨Nat.le_trans size (Nat.zero_le _), Nat.le_trans size (Nat.zero_le _)⟩
    · obtain ⟨cap, share⟩ := Nat.le_min.mp size
      refine ⟨Nat.le_trans share (Nat.max_le.mpr ⟨Nat.le_max_left _ _, ?_⟩), cap⟩
      exact Nat.le_trans (show eligible / 8 ≤ slots / 8 by omega) (Nat.le_max_right _ _)
  | data _ ih | cancel _ ih | release _ ih =>
    exact ⟨Nat.le_trans (by omega) ih.1, Nat.le_trans (by omega) ih.2⟩

-- A claim count is achievable as a count of actual cancellations.
theorem allCancel {slots guard p c v} (run : Run slots guard p c v) :
    Run slots guard 0 (c + p) v := by
  induction p generalizing c with
  | zero => exact run
  | succ p ih =>
    have next := ih (Run.cancel run)
    rw [show c + Nat.succ p = c + 1 + p by omega]
    exact next

-- Two scans on the original rule, each respecting its own size limit.
-- The same counts occur if we wait for all reads to settle but overlook
-- their still occupied slots before the worker publishes a vacancy.
theorem oldRule :
    Run 128 (fun _ _ => True) 0 30 0 ∧ 30 > max 1 (128 / 8) := by
  have first : Run 128 (fun _ _ => True) 16 0 0 :=
    .scan (eligible := 128) (selected := 16) .start trivial (by decide) (by decide)
  have both : Run 128 (fun _ _ => True) 30 0 0 :=
    .scan (eligible := 112) (selected := 14) first trivial (by decide) (by decide)
  exact ⟨allCancel both, by decide⟩

theorem forgetClosing : Run 128 (fun p _ => p = 0) 0 30 0 := by
  have first : Run 128 (fun p _ => p = 0) 16 0 0 :=
    .scan (eligible := 128) (selected := 16) .start rfl (by decide) (by decide)
  have more : Run 128 (fun p _ => p = 0) 14 16 0 :=
    .scan (eligible := 112) (selected := 14) (allCancel first) rfl (by decide) (by decide)
  exact allCancel more

#print axioms oneArrival
#print axioms allCancel
#print axioms oldRule
#print axioms forgetClosing
end IdleBatch
