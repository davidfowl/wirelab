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


-- Model of IoSlice::advance_slices used by Rattle's Output.write_parts.
-- The Write contract bounds n by the total bytes offered. Advancing by
-- exactly the first slice's size must also skip any following empty slices.
def advance : List Bytes → Nat → List Bytes
  | [], _ => []
  | b :: bs, n =>
    if n < b.length then b.drop n :: bs else advance bs (n - b.length)

theorem suffix (bs : List Bytes) (n : Nat) :
    (advance bs n).flatten = bs.flatten.drop n := by
  induction bs generalizing n with
  | nil => simp [advance]
  | cons b bs ih =>
    rw [advance, List.flatten_cons]
    split
    next h => rw [List.flatten_cons, List.drop_append_of_le_length (by omega)]
    next h => rw [ih, ← List.drop_append (l₁ := b), Nat.add_sub_of_le (show b.length ≤ n by omega)]

theorem drained (bs : List Bytes) (n : Nat) :
    advance bs n = [] ↔ bs.flatten.length ≤ n := by
  induction bs generalizing n with
  | nil => simp [advance]
  | cons b bs ih =>
    rw [advance, List.flatten_cons, List.length_append]
    split
    · simp only [List.cons_ne_nil, false_iff]; omega
    · rw [ih]; omega

-- Multiple short writes may span any number of slices. Only successful
-- returns advance the cursor. An interruption contributes no count.
def remaining (bs : List Bytes) (counts : List Nat) :=
  counts.foldl advance bs

def delivered (bs : List Bytes) : List Nat → Bytes
  | [] => []
  | n :: ns => bs.flatten.take n ++ delivered (advance bs n) ns

theorem conservation (bs : List Bytes) (counts : List Nat) :
    delivered bs counts ++ (remaining bs counts).flatten = bs.flatten := by
  induction counts generalizing bs with
  | nil => simp [delivered, remaining]
  | cons n ns ih =>
    change (bs.flatten.take n ++ delivered (advance bs n) ns) ++
      (remaining (advance bs n) ns).flatten = _
    rw [List.append_assoc, ih, suffix, List.take_append_drop]

theorem exactOutput (bs : List Bytes) (counts : List Nat)
    (empty : remaining bs counts = []) : delivered bs counts = bs.flatten := by
  simpa [empty] using conservation bs counts

-- One successful bounded write consumes bytes even when it crosses more
-- than one boundary. Ok(0) cannot establish progress with pending bytes.
theorem decreases (bs : List Bytes) (n : Nat) (fits : n ≤ bs.flatten.length) :
    (advance bs n).flatten.length < bs.flatten.length ↔ 0 < n := by
  rw [suffix, List.length_drop]; omega

-- A fixed empty response can bypass the vector. Even without payload,
-- a negotiated trailer section still contributes wire bytes (RFC 9112 §7.1).
theorem headOnly (head body tail next : Bytes) :
    head ++ next = (head ++ body ++ tail) ++ next ↔ body = [] ∧ tail = [] := by
  constructor
  · intro h
    have sizes := congrArg List.length h
    simp only [List.length_append] at sizes
    exact ⟨List.length_eq_zero_iff.mp (by omega), List.length_eq_zero_iff.mp (by omega)⟩
  · rintro ⟨rfl, rfl⟩
    simp

-- Weakening the boundary test to n ≤ length leaves an empty slice after
-- an exact fit. A byte-only postcondition cannot distinguish it from [].
theorem emptySlice (body : Bytes) :
    [body.drop body.length].flatten = ([] : List Bytes).flatten ∧
    [body.drop body.length] ≠ ([] : List Bytes) := by
  simp

#print axioms headOnly
#print axioms emptySlice
#print axioms suffix
#print axioms drained
#print axioms conservation
#print axioms exactOutput
#print axioms decreases
end VectoredWrite
