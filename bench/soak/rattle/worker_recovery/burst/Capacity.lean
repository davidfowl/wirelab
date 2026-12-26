import Std

namespace Burst

-- Model byte-vector capacity requests for the pinned allocator's make_room.
-- An append gets exactly one slice. Naturals assume successful allocation
-- and no machine overflow. Neither allocator rounding nor RSS is modeled.
def reserve (used cap n : Nat) : Nat :=
  if used + n ≤ cap then cap else max (used + n) (max (cap + cap) 8)

def finish (used cap : Nat) : List Nat → Nat
  | [] => cap
  | n :: rest => finish (used + n) (reserve used cap n) rest

theorem step (used cap n : Nat) :
    cap ≤ reserve used cap n ∧ used + n ≤ reserve used cap n := by
  unfold reserve
  split <;> omega

theorem lower (used cap : Nat) (valid : used ≤ cap) (parts : List Nat) :
    cap ≤ finish used cap parts ∧ used + parts.sum ≤ finish used cap parts := by
  induction parts generalizing used cap with
  | nil => simp [finish, valid]
  | cons n rest ih =>
    have h := step used cap n
    have next := ih (used + n) (reserve used cap n) h.2
    rw [finish, List.sum_cons]
    omega

-- Equality at the end implies no growth at any step by monotonicity.
theorem noGrowth (used cap : Nat) (valid : used ≤ cap) (parts : List Nat) :
    finish used cap parts = cap ↔ used + parts.sum ≤ cap := by
  constructor
  · have h := lower used cap valid parts
    omega
  · induction parts generalizing used cap with
    | nil => simp [finish]
    | cons n rest ih =>
      rw [List.sum_cons]
      intro fits
      have h : used + n ≤ cap := by omega
      rw [finish, reserve, if_pos h]
      exact ih (used + n) cap h (by omega)

theorem granted (grant : Nat) (parts : List Nat) (fits : parts.sum ≤ grant) :
    finish 0 grant parts = grant := by
  exact (noGrowth 0 grant (Nat.zero_le grant) parts).mpr (by omega)

-- With the same decoded length the empty-vector strategy can request
-- different capacities. A one-byte-short grant also forces growth.
example : finish 0 0 [8193] = 8193 ∧ finish 0 0 [4096,4096,1] = 16384 := by decide
example : finish 0 8192 [4096,4096,1] ≠ 8192 := by decide

#print axioms granted
end Burst
