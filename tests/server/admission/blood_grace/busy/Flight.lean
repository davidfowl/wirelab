import Std

namespace Flight

-- Whole requests, one connection, common monotonic ns. For follow-up i:
-- prev = sends[i-1], verified = replies[i-1], attempt = sends[i].
-- waiter is waiter.start. The matched last uninterrupted idle interval
-- starts at the worker's mark (retire.value). selected and retired are
-- log samples. There is no order assumption between mark and verified.
def Before (budget prev verified attempt waiter mark selected retired : Nat) : Prop :=
  prev ≤ verified ∧ verified ≤ attempt ∧ prev ≤ mark ∧
  mark + budget ≤ selected ∧ waiter ≤ selected ∧ selected ≤ retired ∧ retired < attempt

-- The last possible retirement sample is attempt - 1. This is arithmetic
-- feasibility only. A waiter start does not establish queue presence,
-- full occupancy, rank, an empty receive or any real scheduling delay.
theorem marked (budget prev verified attempt waiter mark : Nat) :
    (∃ selected retired, Before budget prev verified attempt waiter mark selected retired) ↔
    prev ≤ verified ∧ verified ≤ attempt ∧ prev ≤ mark ∧
    max (mark + budget) waiter < attempt := by
  constructor
  · rintro ⟨_, _, h⟩
    unfold Before at h
    omega
  · intro h
    refine ⟨attempt - 1, attempt - 1, ?_⟩
    unfold Before
    omega

-- With no worker observations the previous attempt supplies a lower
-- bound on mark. Equality at either cutoff excludes strict pre-attempt
-- retirement, but does not exclude retirement during or after the send.
theorem unlogged (budget prev verified attempt waiter : Nat) :
    (∃ mark selected retired, Before budget prev verified attempt waiter mark selected retired) ↔
    prev ≤ verified ∧ verified ≤ attempt ∧ prev + budget < attempt ∧ waiter < attempt := by
  constructor
  · rintro ⟨mark, h⟩
    have facts := (marked _ _ _ _ _ _).mp h
    omega
  · intro h
    exact ⟨prev, (marked _ _ _ _ _ _).mpr (by omega)⟩

-- A shorter observed client gap forces some idle time to have elapsed
-- before verification. The bound is stated without unsigned underflow.
theorem overlap (budget prev verified attempt waiter mark selected retired : Nat)
    (h : Before budget prev verified attempt waiter mark selected retired) :
    budget + 1 - (attempt - verified) ≤ verified - mark ∧
    (attempt - verified ≤ budget → mark < verified) ∧
    (verified ≤ mark → budget < attempt - verified) := by
  unfold Before at h
  omega

-- Even an exact 30 ms verification-to-attempt gap admits both outcomes
-- for the timing test with identical client and waiter observations.
-- The early mark permits a retirement. A later mark rules it out.
theorem sameGap (budget : Nat) (floor : 100000000 ≤ budget) :
    let verified := budget + 10000000
    let attempt := verified + 30000000
    Before budget 0 verified attempt 20000000 10000000 verified (verified + 1) ∧
    ¬ ∃ s r, Before budget 0 verified attempt 20000000 (verified + 1) s r := by
  simp only [marked, Before]
  omega

example := sameGap 100000000 (by decide)
example := sameGap 300000000 (by decide)

-- busy requests a 30 ms sleep after a successful follow-up, not before
-- the first follow-up. A lower bound on sleep gives no upper bound on
-- the next attempt, even when verification precedes the worker mark.
example : 30000000 ≤ 350000000 - 10000000 ∧
    Before 100000000 0 10000000 350000000 30000000 20000000 120000000 120000001 ∧
    Before 300000000 0 10000000 350000000 30000000 20000000 320000000 320000001 := by
  unfold Before
  omega

#print axioms marked
#print axioms unlogged
#print axioms overlap
#print axioms sameGap
end Flight
