import Std

namespace RelayRoute

-- Hop zero is the donor's own inbox. The payload's room never changes.
def destination (room hop : Nat) : Nat := (room + hop) % 4

def successor (worker : Nat) : Nat := (worker + 1) % 4

theorem first (room : Nat) (valid : room < 4) : destination room 0 = room := by
  unfold destination
  omega

theorem clockwise (room hop : Nat) :
    destination room (hop + 1) = successor (destination room hop) := by
  unfold destination successor
  omega

theorem followsRoute (room length : Nat) (worker : Nat → Nat)
    (valid : room < 4) (start : worker 0 = room)
    (relay : ∀ i, i + 1 < length → worker (i + 1) = successor (worker i))
    (i : Nat) (h : i < length) : worker i = destination room i := by
  induction i with
  | zero => rw [start, first room valid]
  | succ i ih => rw [relay i h, ih (by omega), clockwise]

-- Relay.perPublication bounds the number accepted by four. A refusal
-- ends the chain, so any prefix of actual receives has the same bound.
-- Assume exactly one consumer per inbox and one successor at most.
theorem noRepeat (room length i j : Nat)
    (bounded : length ≤ 4) (hi : i < length) (hj : j < length)
    (same : destination room i = destination room j) : i = j := by
  unfold destination at same
  omega

-- The length hypothesis is tight, even for a perfectly routed chain.
example : destination 3 0 = destination 3 4 := by decide

-- One pending message per worker. Already received hints are outside
-- this count and can coexist with another offer in that worker's inbox.
theorem capacity (a b c d : Nat)
    (ha : a ≤ 1) (hb : b ≤ 1) (hc : c ≤ 1) (hd : d ≤ 1) :
    a + b + c + d ≤ 4 := by omega

end RelayRoute

def main : IO Unit := do
  for i in [:4] do
    IO.println s!"{i} {RelayRoute.successor i}"
