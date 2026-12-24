namespace VectoredWrite

-- Model of transmit_pair and transmit_from in src/blood/transport.blood.
-- Assume each successful send consumes the reported prefix in buffer order
-- and offsets fit in u64. This proves the byte arithmetic, not the compiled
-- Blood code, kernel behavior, or eventual progress under a deadline.
abbrev Bytes := List UInt8

def pending (head body : Bytes) (pos : Nat) : Bytes :=
  if pos < head.length then head.drop pos ++ body
  else body.drop (pos - head.length)

theorem resume (head body : Bytes) (pos : Nat) :
    pending head body pos = (head ++ body).drop pos := by
  unfold pending
  split
  next h => exact (List.drop_append_of_le_length (Nat.le_of_lt h)).symm
  next h => rw [← List.drop_append (l₁ := head), Nat.add_sub_of_le (Nat.le_of_not_gt h)]

-- A send can finish the head and consume some of the body in one call.
theorem step (head body : Bytes) (pos n : Nat) :
    (pending head body pos).take n ++ pending head body (pos + n) =
      pending head body pos := by
  rw [resume, resume, ← List.drop_drop, List.take_append_drop]

theorem progress (head body : Bytes) (pos n : Nat)
    (positive : 0 < n) (fits : n ≤ (pending head body pos).length) :
    pos + n ≤ (head ++ body).length ∧
    (pending head body (pos + n)).length < (pending head body pos).length := by
  simp only [resume, List.length_drop] at fits ⊢
  omega

def sent (head body : Bytes) (pos : Nat) : List Nat → Bytes
  | [] => []
  | n :: ns => (pending head body pos).take n ++ sent head body (pos + n) ns

theorem partialWrites (head body : Bytes) (pos : Nat) (counts : List Nat) :
    sent head body pos counts ++ pending head body (pos + counts.sum) =
      pending head body pos := by
  induction counts generalizing pos with
  | nil => simp [sent]
  | cons n ns ih =>
      rw [sent, List.sum_cons, ← Nat.add_assoc, List.append_assoc, ih, step]

theorem complete (head body : Bytes) (counts : List Nat)
    (done : counts.sum = (head ++ body).length) :
    sent head body 0 counts = head ++ body := by
  simpa only [resume, Nat.zero_add, done, List.drop_length, List.append_nil,
    List.drop_zero] using partialWrites head body 0 counts

-- Restarting the body at zero after crossing the boundary always repeats bytes.
theorem restartDuplicates (head body : Bytes) (pos : Nat)
    (crossed : head.length < pos) (valid : pos ≤ (head ++ body).length) :
    (head ++ body).take pos ++ body ≠ head ++ body := by
  intro same
  have sizes := congrArg List.length same
  simp only [List.length_append, List.length_take] at valid sizes
  omega

end VectoredWrite
