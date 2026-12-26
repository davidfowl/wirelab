import Std

namespace IdleInput

-- One Fill call, one reader. Assume a zero-byte NetworkStream wait
-- consumes no bytes, holds no reference to the input array, and finishes
-- before the next read. Assume successful pool operations and no concurrent
-- disposal. This checks a model, not .NET scheduling or compiled C#.
inductive Lease where
  | held (unread : List UInt8)
  | returned

inductive Step where
  | release | rent | read | cancel

-- Releasing clears all bytes. A replacement starts with no valid input.
-- Reject a second release, a second rent, a positive-size read over unread
-- bytes, or entry to the cancellation handler without a writable buffer.
def run : Lease → List Step → Option Lease
  | state, [] => some state
  | .held _, .release :: tail => run .returned tail
  | .returned, .rent :: tail => run (.held []) tail
  | .held [], .read :: tail => run (.held []) tail
  | .held bytes, .cancel :: tail => run (.held bytes) tail
  | _, _ => none

-- Stop before a positive-size read, or at cancellation handling, where
-- idle retirement may need a read under the original header deadline.
def plan (unread : List UInt8) (idleNetwork suspended cancelled : Bool) : List Step :=
  if unread.isEmpty then
    let restore := if idleNetwork && suspended then [Step.release, .rent] else []
    restore ++ [if cancelled then .cancel else .read]
  else []

theorem buffered (first : UInt8) (rest : List UInt8) (idle suspended cancelled : Bool) :
    plan (first :: rest) idle suspended cancelled = [] := by rfl

theorem releasesOnlyWhenWaiting (unread : List UInt8) (idle suspended cancelled : Bool) :
    Step.release ∈ plan unread idle suspended cancelled ↔
      unread = [] ∧ idle = true ∧ suspended = true := by
  cases unread <;> cases idle <;> cases suspended <;> cases cancelled <;> simp [plan]

theorem safe (unread : List UInt8) (idle suspended cancelled : Bool) :
    run (.held unread) (plan unread idle suspended cancelled) = some (.held unread) := by
  cases unread <;> cases idle <;> cases suspended <;> cases cancelled <;> rfl

-- Moving Rent after the await, outside finally, works on success but
-- reaches the retirement handler without a lease on cancellation.
example : run (.held []) [.release, .rent, .read] = some (.held []) ∧
    run (.held []) [.release, .cancel] = none := by
  exact ⟨rfl, rfl⟩

-- Returning the array before the unread guard loses even one buffered byte.
example : run (.held [71]) [.release, .rent] ≠ some (.held [71]) := by
  simp [run]

end IdleInput
