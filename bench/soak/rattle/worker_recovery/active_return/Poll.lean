import Std

namespace Poll

-- A call at Room.work's next=None gate. The count is after this
-- worker's own registration has been removed, under the gate mutex.
inductive Wait where | asleep | finite | forever | stop
  deriving DecidableEq

def enter (index busy : Nat) (used ring : Bool) : Wait :=
  if !ring && !used && decide (index ≥ busy + 2) then .asleep
  else if ring then .stop else if used then .finite else .forever

theorem pending (index busy : Nat) :
    enter index busy true false = .finite := by
  simp [enter]

theorem opens (index busy : Nat) (used : Bool) :
    (enter index busy used false = .asleep ∧ enter index (busy+1) used false ≠ .asleep)
    ↔ (used = false ∧ index = (busy+1)+1) := by
  cases used <;> simp [enter] <;> omega

-- The guard has already disarmed the timer. A lost claim stays
-- counted, in epoll, and bypasses the condition variable.
def expire (index busy free : Nat) (ring : Bool) : Wait :=
  if free > 1 then enter index busy false ring else .forever

theorem afterExpiry (index busy free : Nat) (ring : Bool) :
    expire index busy free ring ≠ .finite ∧
    (free = 1 → expire index busy free ring = .forever) := by
  by_cases hc : free > 1 <;> by_cases hi : index ≥ busy + 2 <;>
    cases ring <;> simp [expire, enter, hc, hi] <;> omega

-- Eligibility is not the same as being counted in the next poll.
example : enter 3 0 true false = .finite ∧ expire 3 0 2 false = .asleep ∧
          expire 3 0 1 false = .forever := by decide

end Poll
