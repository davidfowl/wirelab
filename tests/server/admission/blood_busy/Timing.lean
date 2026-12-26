import Std

namespace BloodBusy

-- A client sends the previous GET, verifies its reply and attempts the next
-- GET. The worker may already be idle before the client verifies the reply.
-- All samples are monotonic nanoseconds in the same time namespace.
def floorNs : Nat := 100000000

def fits (prev mark selected retired attempt : Nat) : Prop :=
  prev ≤ mark ∧ mark + floorNs ≤ selected ∧ selected ≤ retired ∧ retired < attempt

-- The last possible decision sample is attempt - 1. This characterizes
-- arithmetic feasibility only. It does not posit an execution, a queued
-- waiter, or a minimum delay for logging or network delivery.
theorem possible (prev mark attempt : Nat) :
    (∃ selected retired, fits prev mark selected retired attempt) ↔
    prev ≤ mark ∧ mark + floorNs < attempt := by
  constructor
  · rintro ⟨_, _, h⟩
    unfold fits at h
    omega
  · intro h
    exact ⟨mark + floorNs, mark + floorNs, h.1, Nat.le_refl _, Nat.le_refl _, h.2⟩

-- These are bounds on elapsed time BEFORE reply verification and BEFORE
-- the worker became idle. Neither quantity is a duration of client sleep.
theorem bounds (prev mark selected retired verified attempt : Nat)
    (h : fits prev mark selected retired attempt) (hv : verified ≤ attempt) :
    floorNs + 1 - (attempt - verified) ≤ verified - mark ∧
    mark - prev ≤ attempt - prev - (floorNs + 1) := by
  unfold fits at h
  omega

-- The lower bound is attainable in this arithmetic model, even for a
-- client whose entire pause fits after selection.
theorem tight (pause : Nat) :
    ∃ mark verified attempt selected retired,
      fits 0 mark selected retired attempt ∧ verified ≤ attempt ∧
      attempt - verified = pause ∧ verified - mark = floorNs + 1 - pause := by
  refine ⟨0, floorNs + 1 - pause, (floorNs + 1 - pause) + pause, floorNs, floorNs, ?_⟩
  unfold fits
  omega

#print axioms possible
#print axioms bounds
#print axioms tight
end BloodBusy
