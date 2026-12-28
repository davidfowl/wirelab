import Std

namespace HeadScratch

def reclaim (old capacity : Nat) (complete : Bool) : Nat :=
  if complete && capacity <= 512 then capacity else old

-- Old is zero after a take. A worker resuming another worker's reply
-- can have an unrelated spare. Dropping a large head preserves it.
theorem bounded (old capacity : Nat) (complete : Bool) (h : old ≤ 512) :
    reclaim old capacity complete ≤ 512 := by
  unfold reclaim
  split
  · simp_all
  · exact h

theorem park (old capacity : Nat) : reclaim old capacity false = old := by
  simp [reclaim]

theorem at_cap (old : Nat) : reclaim old 512 true = 512 := by
  simp [reclaim]

theorem over (old capacity : Nat) (h : 512 < capacity) :
    reclaim old capacity true = old := by
  simp [reclaim, Nat.not_le.mpr h]

theorem pool (capacities : List Nat) (h : ∀ n ∈ capacities, n ≤ 512) :
    capacities.sum ≤ capacities.length * 512 := by
  induction capacities with
  | nil => simp
  | cons cap tail ih =>
    have head := h cap (by simp)
    have rest := ih (by intro n mem; exact h n (by simp [mem]))
    simp only [List.sum_cons, List.length_cons, Nat.add_mul]
    omega

-- Delivery advances by the actual number of bytes written. Rebuilding
-- the same parts and skipping exactly this prefix reproduces the wire.
theorem resume (head body trailer : List UInt8) (sent : Nat) :
    let wire := head ++ body ++ trailer
    wire.take sent ++ wire.drop sent = wire := by
  simp

end HeadScratch
