import Std

namespace ReplyLedger

-- Four non-pipelined peers. Each contributes at most one reservation.
-- One term per sequentially consistent update of Room.unsent. Resume
-- removes any one entry, including when a different worker takes it.
-- The bytes in the entry are kept unchanged until the subtraction.
inductive Reachable (peers maxCharge : Nat) : List Nat → Nat → Prop where
  | start : Reachable peers maxCharge [] 0
  | park {xs held bytes} : Reachable peers maxCharge xs held →
      xs.length < peers → bytes ≤ maxCharge →
      Reachable peers maxCharge (bytes :: xs) (held + bytes)
  | resume {front back held bytes} :
      Reachable peers maxCharge (front ++ bytes :: back) held →
      Reachable peers maxCharge (front ++ back) (held - bytes)

private theorem sumAppend (a b : List Nat) : (a ++ b).sum = a.sum + b.sum := by
  induction a with
  | nil => simp
  | cons x xs ih => simp [ih, Nat.add_assoc]

-- The bound relates the independent list of outstanding obligations to
-- the actual counter. Merely observing a zero counter could miss a
-- subtraction applied twice or a reservation omitted earlier.
theorem conservation {p m xs h} (r : Reachable p m xs h) :
    h = xs.sum ∧ xs.length ≤ p ∧ ∀ b ∈ xs, b ≤ m := by
  induction r with
  | start => simp
  | park _ room fits ih =>
    rcases ih with ⟨same, _, bounded⟩
    simp [same, Nat.add_comm, fits, Nat.succ_le_of_lt room]
    exact bounded
  | @resume front back held bytes _ ih =>
    rcases ih with ⟨same, count, bounded⟩
    simp only [sumAppend, List.sum_cons] at same
    simp only [List.length_append, List.length_cons] at count
    refine ⟨by rw [sumAppend]; omega, by rw [List.length_append]; omega, ?_⟩
    intro b member
    apply bounded
    simp only [List.mem_append, List.mem_cons] at *
    exact member.imp_right Or.inr

theorem bound {p m xs h} (r : Reachable p m xs h) : h ≤ p * m := by
  obtain ⟨same, count, bounded⟩ := conservation r
  rw [same]
  apply Nat.le_trans _ (Nat.mul_le_mul_right m count)
  clear r same count
  induction xs with
  | nil => simp
  | cons b bs ih =>
    have head := bounded b (by simp)
    have tail := ih (fun a ha => bounded a (by simp [ha]))
    rw [List.sum_cons, List.length_cons, Nat.succ_mul, Nat.add_comm _ m]
    exact Nat.add_le_add head tail

theorem drained {p m h} (r : Reachable p m [] h) : h = 0 :=
  (conservation r).1

-- This workload's envelope, including the status line and Date, is 81 B.
-- In any modeled prefix the eviction path cannot be needed and even
-- intermediate sums fit u64. This says nothing about allocator pages.
example {xs h} (r : Reachable 4 (6291456 + 81) xs h) : h < 134217728 :=
  Nat.lt_of_le_of_lt (bound r) (by decide)

end ReplyLedger
