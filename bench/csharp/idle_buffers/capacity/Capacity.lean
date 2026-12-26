import Std

namespace Capacity

-- Application.SelectWrite, restricted to nonempty, non-chunked content.
-- Count includes everything already serialized. Stock starts at 8 KiB.
def stock : Nat := 8192
def room (capacity count : Nat) : Nat :=
  max (capacity - count) (stock - count)

theorem sameFree (capacity count : Nat) (small : capacity ≤ stock) :
    room capacity count = stock - count := by
  unfold room
  omega

theorem boundary (capacity count size : Nat) (valid : count ≤ capacity)
    (small : capacity ≤ stock) :
    size ≤ room capacity count ↔ count + size ≤ stock := by
  unfold room
  omega

theorem exactFit (capacity count : Nat) (valid : count ≤ capacity)
    (small : capacity ≤ stock) (nonempty : count < stock) :
    0 < stock - count ∧ stock - count ≤ room capacity count ∧
    room capacity count < stock - count + 1 := by
  unfold room
  omega

-- On this path the combined bytes need at most 8 KiB. Reserve's growth
-- strategy and the array actually returned by the pool are separate.
theorem grow (capacity count size : Nat) (valid : count ≤ capacity)
    (small : capacity ≤ stock) (full : capacity - count < size)
    (combine : size ≤ room capacity count) :
    capacity < count + size ∧ count + size ≤ stock := by
  have := (boundary capacity count size valid small).mp combine
  omega

-- Uncapped doubling also fits when the old buffer is at most half-size.
theorem double (capacity count size : Nat) (valid : count ≤ capacity)
    (half : 2 * capacity ≤ stock) (combine : size ≤ room capacity count) :
    max (count + size) (2 * capacity) ≤ stock := by
  have := (boundary capacity count size valid (by omega)).mp combine
  omega

-- A compact writer using physical free space alone splits this 1 KiB body.
theorem compact : 256 - 80 < 1024 ∧ 1024 ≤ room 256 80 ∧ 80 + 1024 ≤ stock := by
  decide

-- These statements do not verify the C# caller, copy, pool or transport.
end Capacity
