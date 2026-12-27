import Std

-- The unchanged WriteSide.Try drops min(sent, head.Length) from the
-- first segment and sent - min(...) from the second. A blocked send
-- is modelled as zero bytes. No pointer escapes the synchronous call.
theorem suffix (head body : List UInt8) (sent : Nat) :
    head.drop (min sent head.length) ++ body.drop (sent - min sent head.length) =
    (head ++ body).drop sent := by
  by_cases h : sent ≤ head.length
  · rw [Nat.min_eq_left h, Nat.sub_self, List.drop_zero, List.drop_append_of_le_length h]
  · have e : head.length ≤ sent := by omega
    rw [Nat.min_eq_right e, List.drop_length, List.nil_append, ← List.drop_append (l₁ := head) (sent - head.length), Nat.add_sub_of_le e]
