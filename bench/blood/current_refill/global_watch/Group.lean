import Std

-- Offsets in one group correspond to consecutive reverse event indices.
def stopAt (count start : Nat) := if count - start > 16 then start + 16 else count

theorem nextGroup (count start : Nat) (more : start < count) :
    start < stopAt count start ∧ stopAt count start ≤ count ∧
      stopAt count start - start ≤ 16 := by
  unfold stopAt
  split <;> omega

theorem reversed (count start n : Nat) (more : start < count)
    (member : start ≤ n ∧ n < stopAt count start) :
    count - 1 - n < count ∧ count - 1 - (count - 1 - n) = n := by
  have h := nextGroup count start more
  omega

theorem distinct (count a b : Nat) (earlier : a < b) (bound : b < count) :
    count - 1 - a > count - 1 - b := by omega
