import Std

namespace IdleRetry

-- One idle receive, before success, EOF or cancellation. Bytes are
-- counted, but the pending kernel report and the watch bit coalesce.
-- Arrival makes an edge pending even if a previous edge is outstanding.
-- A notification can be stale. There is no bound on stale wakeups.
inductive Stage where
  | parked | attempt | rearm
  deriving DecidableEq

-- Indices: stage, unread bytes, kernel report pending, watch bit, and
-- bytes of receive destination. retain models a positive wait on a miss.
-- late discards a report between WouldBlock and the next wait.
inductive Prefix (late retain : Bool) (capacity : Nat) :
    Stage → Nat → Bool → Bool → Nat → Prop where
  | start : Prefix late retain capacity .parked 0 false false 0
  | arrive {s n edge ready size} (extra : Nat) :
      Prefix late retain capacity s n edge ready size →
      Prefix late retain capacity s (n + extra + 1) true ready size
  | wake {n edge size} :
      Prefix late retain capacity .parked n edge false size →
      Prefix late retain capacity .attempt n false false capacity
  | collect {s n edge ready size} :
      Prefix late retain capacity s n edge ready size → s ≠ .parked →
      Prefix late retain capacity s n false true size
  | consume {n edge ready} :
      Prefix late retain capacity .attempt n edge ready capacity →
      Prefix late retain capacity .attempt n edge false capacity
  -- WouldBlock observes zero unread bytes at the instant of the try.
  | miss {edge ready} :
      Prefix late retain capacity .attempt 0 edge ready capacity →
      Prefix late retain capacity .rearm 0 edge ready 0
  | retry {n edge} :
      Prefix late retain capacity .rearm n edge true 0 → late = false →
      Prefix late retain capacity .attempt n edge false capacity
  | sleep {n edge ready} :
      Prefix late retain capacity .rearm n edge ready 0 →
      (ready = false ∨ late = true) →
      Prefix late retain capacity .parked n edge false (if retain then capacity else 0)

-- Independent of the buffer policy. On the way to a new wait, unread
-- data must still have a kernel report or a stored notification.
theorem covered {retain capacity s n edge ready size}
    (run : Prefix false retain capacity s n edge ready size) :
    s = .attempt ∨ n = 0 ∨ edge = true ∨ ready = true := by
  induction run with
  | start => exact .inr (.inl rfl)
  | arrive => exact .inr (.inr (.inl rfl))
  | wake | retry | consume => exact .inl rfl
  | collect => exact .inr (.inr (.inr rfl))
  | miss => exact .inr (.inl rfl)
  | sleep _ allowed ih =>
    simp at allowed
    subst_vars
    simpa using ih

theorem noLostEdge {retain capacity n edge size}
    (run : Prefix false retain capacity .parked n edge false size) (data : 0 < n) :
    edge = true := by
  simpa [Nat.ne_of_gt data] using covered run

-- Destination ownership is a separate obligation. A correct answer
-- alone would not exclude the positive wait.
theorem emptyWait {late capacity s n edge ready size}
    (run : Prefix late false capacity s n edge ready size) :
    s = .parked → size = 0 := by
  induction run with
  | start => simp
  | arrive _ _ ih => exact ih
  | wake | consume | miss | retry => simp
  | collect _ active _ => exact fun h => False.elim (active h)
  | sleep => simp

-- A single stale report suffices to distinguish both altered rules.
theorem retainedWindow (capacity : Nat) :
    Prefix false true capacity .parked 0 false false capacity :=
  .sleep (.miss (.wake .start)) (.inl rfl)

theorem queuedAsleep (capacity extra : Nat) :
    Prefix true false capacity .parked (extra + 1) false false 0 := by
  have queued : Prefix true false capacity .rearm (0 + extra + 1) true false 0 :=
    .arrive extra (.miss (.wake .start))
  rw [Nat.zero_add] at queued
  exact .sleep (.collect queued (by decide)) (.inr rfl)

example : Prefix true false 8192 .parked 27 false false 0 :=
  queuedAsleep 8192 26

#print axioms noLostEdge
#print axioms emptyWait
#print axioms retainedWindow
#print axioms queuedAsleep

end IdleRetry
