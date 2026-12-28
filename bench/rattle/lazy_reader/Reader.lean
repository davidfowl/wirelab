import Std

namespace RepeatReader

def keep (pending : Nat) (capacity : Nat) : Bool :=
  pending != 0 || capacity == 2048

theorem buffered (pending capacity : Nat) (h : 0 < pending) :
    keep pending capacity = true := by
  simp [keep, Nat.ne_of_gt h]

theorem empty (capacity : Nat) :
    keep 0 capacity = true ↔ capacity = 2048 := by
  simp [keep]

-- Charge an idle slot once, whether it preserves a large reader
-- with unread bytes or a short reader that may be empty.
def retained (short large : Nat) := 2048 * short + 8192 * large

theorem mixed (short large slots : Nat) (h : short + large ≤ slots) :
    retained short large ≤ 8192 * slots := by
  unfold retained
  omega

theorem idle (short reused : Nat) (h : short ≤ reused) :
    retained short 0 ≤ 2048 * reused := by
  unfold retained
  omega

-- The first exchange already returned empty. Start the next visit
-- bare. Each step is one further visit on the same connection, which
-- again returns empty. The pair records cumulative requested bytes
-- and retained capacity, where zero means a bare socket.
def charges (adaptive : Bool) : Nat → Nat × Nat
  | 0 => (0, 0)
  | n+1 =>
    let (total, parked) := charges adaptive n
    let requested := if parked = 0 then (if adaptive then 2048 else 8192) else 0
    let capacity := parked + requested
    (total + requested, if adaptive && keep 0 capacity then capacity else 0)

theorem baseline (n : Nat) :
    charges false n = (8192 * n, 0) := by
  induction n with
  | zero => rfl
  | succ n ih => simp [charges, ih, Nat.mul_succ]

theorem short_reused (n : Nat) :
    charges true (n+1) = (2048, 2048) := by
  induction n with
  | zero => rfl
  | succ n ih =>
    rw [charges, ih]
    rfl

-- The first repeat saves 6 KiB and every later visit saves 8 KiB.
-- The tradeoff is 2 KiB retained for the surviving connection.
theorem repeat_visits (n : Nat) :
    (charges false (n+1)).1 - (charges true (n+1)).1 = 6144 + 8192 * n ∧
    (charges true (n+1)).2 = 2048 ∧ (charges false (n+1)).2 = 0 := by
  rw [baseline, short_reused]
  refine ⟨?_, rfl, rfl⟩
  change 8192 * (n+1) - 2048 = 6144 + 8192 * n
  omega

example : (charges false 20).1 - (charges true 20).1 = 161792 := by
  exact (repeat_visits 19).1

example : retained 100 0 = 204800 := by decide
example : retained 1000 0 = 2048000 := by decide
example : retained 1024 0 = 2097152 := by decide

end RepeatReader
