import Eligible

namespace Prefix

-- busy counts registered, non-bell events, including stale ones.
def limit (busy : Nat) : Nat := max (busy + 1) 2

def wake (after : Nat) : Option Nat := if after > 1 then some after else none

-- At a fixed busy count, remove exactly one index when there is work.
-- For a pool of n workers that index matters only when it is below n.
theorem difference (i busy : Nat) :
    (i < busy + 2 ∧ i ≥ limit busy) ↔ 0 < busy ∧ i = busy + 1 := by
  unfold limit
  omega

theorem notify (i busy : Nat) :
    (i ≥ limit busy ∧ i < limit (busy + 1)) ↔ wake (busy + 1) = some i := by
  unfold limit wake
  split <;> simp <;> omega

def sleeps (i busy : Nat) (pending stop : Bool) : Prop :=
  stop = false ∧ pending = false ∧ i ≥ limit busy

theorem bypass (i busy : Nat) (pending stop : Bool) (h : pending ∨ stop) :
    ¬sleeps i busy pending stop := by
  cases pending <;> cases stop <;> simp_all [sleeps]

-- Eligible, including a worker with a pending timeout. This says
-- nothing about scheduling, execution of cleanup or readiness in epoll.
theorem available (work : Nat → Bool) (n busy : Nat)
    (ledger : Eligible.count work n = busy) :
    min (if busy = 0 then 2 else 1) (n - busy) ≤
      Eligible.count (fun i => !work i) (min n (limit busy)) := by
  have := Eligible.monotone work (min n (limit busy)) n (by omega)
  have := Eligible.partition work (min n (limit busy))
  unfold limit at *
  split <;> omega

-- If every earlier event led to a distinct, still-blocked handler,
-- a fresh thread can enter at every layer of this prefix.
def admitted (n busy : Nat) : Nat := min n (limit busy)

theorem chain (n busy : Nat) (remaining : busy < n) : busy < admitted n busy := by
  unfold admitted limit
  omega

#print axioms notify
#print axioms available
end Prefix

def main : IO Unit := do
  for busy in List.range 4 do
    IO.println (Prefix.admitted 4 busy)
