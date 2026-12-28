import Std

-- Fixed bytes, exact cursor arithmetic. A positive count accepts that
-- prefix. Zero denotes WouldBlock, not an Ok(0) result (a write error).
-- Compare the same finite outcomes, without assuming identical OS events.
abbrev Bytes := List UInt8
def single (b : Bytes) (sent : Nat) := b.drop sent
def pair (b : Bytes) (sent : Nat) := (b.drop sent).take (b.length - sent) ++ []

theorem sameOffer : pair = single := by
  funext b sent
  simp [pair, single, List.take_of_length_le]

def valid (len sent : Nat) : List Nat → Prop
  | [] => sent ≤ len
  | n :: rest => sent < len ∧ n ≤ len - sent ∧ valid len (sent + n) rest

def output (offer : Bytes → Nat → Bytes) (b : Bytes) (sent : Nat) : List Nat → Bytes
  | [] => []
  | n :: rest => (offer b sent).take n ++ output offer b (sent + n) rest

theorem blocked (offer : Bytes → Nat → Bytes) (b : Bytes) (sent : Nat) (rest : List Nat) :
    output offer b sent (0 :: rest) = output offer b sent rest := by
  simp [output]

theorem ordered (b : Bytes) (sent : Nat) (counts : List Nat)
    (ok : valid b.length sent counts) :
    (output single b sent counts).length = counts.sum ∧
    output single b sent counts ++ b.drop (sent + counts.sum) = b.drop sent := by
  induction counts generalizing sent with
  | nil => simp [output]
  | cons n rest ih =>
    obtain ⟨_, fits, next⟩ := ok
    obtain ⟨size, suffix⟩ := ih (sent + n) next
    simp only [output, single, List.sum_cons, List.length_append, List.length_take,
      List.length_drop, Nat.min_eq_left fits, size, ← Nat.add_assoc, List.append_assoc, suffix]
    rw [← List.drop_drop, List.take_append_drop]
    exact ⟨trivial, rfl⟩

theorem resume (b : Bytes) (sent : Nat) (counts : List Nat)
    (ok : valid b.length sent counts) :
    output pair b sent counts = output single b sent counts ∧
    b.take sent ++ output single b sent counts ++ b.drop (sent + counts.sum) = b := by
  rw [sameOffer, List.append_assoc, (ordered b sent counts ok).2, List.take_append_drop]
  exact ⟨rfl, rfl⟩
