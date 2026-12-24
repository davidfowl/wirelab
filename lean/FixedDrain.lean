import Std

namespace FixedDrain
abbrev Bytes := List UInt8

-- A final head may already have been committed. Keep draining without
-- retaining payload. Preserve the unread suffix, including future packets.
def drain (left : Nat) : List Bytes → Option Bytes
  | [] => if left = 0 then some [] else none
  | b :: bs =>
    if left ≤ b.length then some (b.drop left ++ bs.flatten)
    else drain (left - b.length) bs

theorem exact (left : Nat) (packets : List Bytes) :
    drain left packets =
      if left ≤ packets.flatten.length then some (packets.flatten.drop left) else none := by
  induction packets generalizing left with
  | nil => simp [drain]
  | cons b bs ih =>
    rw [drain,List.flatten_cons,List.length_append]
    by_cases h : left ≤ b.length
    · rw [if_pos h,if_pos (by omega),List.drop_append_of_le_length h]
    · rw [if_neg h,ih,List.drop_append_eq_append_drop,List.drop_eq_nil_of_le (show b.length ≤ left by omega),List.nil_append]
      split <;> split <;> first | rfl | omega

theorem afterHead (body next : Bytes) (packets : List Bytes)
    (stream : packets.flatten = body ++ next) :
    drain body.length packets = some next := by
  rw [exact,stream]
  simp

theorem premature (body missing : Bytes) (packets : List Bytes)
    (stream : packets.flatten ++ missing = body) (lost : missing ≠ []) :
    drain body.length packets = none := by
  rw [exact,← stream,List.length_append,if_neg]
  have pos : 0 < missing.length := List.length_pos_iff.mpr lost
  omega

-- If the caller omits even one declared byte before starting the next
-- message, a correct reader consumes that byte from the next message.
theorem omitted (sent : Bytes) (first : UInt8) (rest : Bytes) :
    drain (sent.length+1) [sent, first :: rest] = some rest := by
  rw [exact]
  simp

#print axioms omitted
#print axioms exact
#print axioms afterHead
#print axioms premature
end FixedDrain
