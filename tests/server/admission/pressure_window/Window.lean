import Std

namespace PressureWindow

-- #223. Model the outer listener poll. A newly started watcher has no
-- history. A negative observation clears it even if a waiter arrives later.
def observe (prior : Option Nat) (now : Nat) (restart positive : Bool) : Option Nat :=
  if positive then some (if restart then now else prior.getD now) else none

theorem reset (prior : Option Nat) (now later : Nat) (restart : Bool) :
    observe prior now restart false = none ∧
    observe (observe prior now restart false) later false true = some later ∧
    observe prior now true true = some now := by
  simp [observe]

-- Between resets no reply, failed claim, or subsequent positive poll
-- advances the anchor. The scan times need not be evenly spaced here.
def continueAt (prior : Option Nat) (now : Nat) := observe prior now false true

theorem nonrenewal (first : Nat) (later : List Nat) :
    later.foldl continueAt (continueAt none first) = some first := by
  induction later with
  | nil => rfl
  | cons _ _ ih => exact ih

-- One full slot, fresh sweep, no outstanding retirement, monotone ticks.
-- A stamp denotes an idle slot only. No claim about a racing read, closing
-- the connection, or completion of the queued request follows from age.
def floorTicks (first now : Nat) (replied : Bool) : Nat :=
  if replied && decide (now < first + 500) then 300 else 100

def eligible (first now stamp : Nat) (replied : Bool) : Prop :=
  stamp + floorTicks first now replied ≤ now

theorem eligibility (first now stamp : Nat) (replied : Bool) :
    eligible first now stamp replied ↔
      stamp + 100 ≤ now ∧ (replied = true → now < first + 500 → stamp + 300 ≤ now) := by
  cases replied <;> simp [eligible, floorTicks] <;> split <;> omega

theorem stockAfter (first now stamp : Nat) (replied : Bool) (elapsed : first + 500 ≤ now) :
    eligible first now stamp replied ↔ stamp + 100 ≤ now := by
  rw [eligibility]
  simp [Nat.not_lt.mpr elapsed]

-- One reply at zero and n follow-ups, all reusable. At a tie, poll before
-- the new reply replaces the old stamp. Poll indices start at one.
def latest (period n now : Nat) := period * min n ((now - 1) / period)
def tick (poll : Nat) := 100 * poll

-- The first outer positive poll is at 100. Even a three-follow-up stream
-- leaves the last observed stamp at 450 when the sixth poll runs.
theorem firstOpportunity (n poll : Nat) (enough : 3 ≤ n) (range : 1 ≤ poll ∧ poll ≤ 6) :
    eligible 100 (tick poll) (latest 150 n (tick poll)) true ↔ poll = 6 := by
  rw [eligibility]
  simp [tick, latest]
  omega

-- #161's fixed post-reply floor instead waits for the final stamp plus
-- 300. With seven follow-ups this first happens on poll 14.
theorem fixed (n poll : Nat) :
    latest 150 n (tick poll) + 300 ≤ tick poll ↔ 150 * n + 300 ≤ tick poll := by
  simp only [latest]
  omega

example (poll : Nat) :
    latest 150 7 (tick poll) + 300 ≤ tick poll ↔ 14 ≤ poll := by
  rw [fixed]
  unfold tick
  omega

-- At a 75-tick reply cadence even stock never sees a sufficiently old
-- stamp while replies continue. The window cannot promise admission by
-- any fixed poll based on its expiry alone. Arbitrary horizons abstract
-- away the request quota. Eight follow-ups suffice through poll six.
theorem fast (n poll : Nat) (ongoing : tick poll ≤ 75 * n) :
    latest 75 n (tick poll) + 100 > tick poll ∧
    ¬ eligible 100 (tick poll) (latest 75 n (tick poll)) true := by
  rw [eligibility]
  simp only [latest]
  omega

theorem noUniformBound (horizon : Nat) :
    ∃ n, ∀ poll ≤ horizon, ¬ eligible 100 (tick poll) (latest 75 n (tick poll)) true := by
  refine ⟨2 * horizon, ?_⟩
  intro poll h
  exact (fast _ poll (by unfold tick; omega)).2

example (poll : Nat) (h : poll ≤ 6) :
    ¬ eligible 100 (tick poll) (latest 75 8 (tick poll)) true :=
  (fast 8 poll (by unfold tick; omega)).2

-- The last reply arrives immediately after poll six. Derive the first
-- possible admissions for the three compiled one-slot schedules.
theorem afterFastStream (poll : Nat) :
    let now := tick poll
    let stamp := latest 75 8 now
    (stamp + 100 ≤ now ↔ 7 ≤ poll) ∧
    (stamp + 300 ≤ now ↔ 9 ≤ poll) ∧
    (eligible 100 now stamp true ↔ 7 ≤ poll) := by
  simp only [eligibility, latest, tick]
  omega

#print axioms reset
#print axioms nonrenewal
#print axioms eligibility
#print axioms stockAfter
#print axioms firstOpportunity
#print axioms fixed
#print axioms fast
#print axioms afterFastStream
#print axioms noUniformBound
end PressureWindow
