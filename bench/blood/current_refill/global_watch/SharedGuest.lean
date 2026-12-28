import Std

-- Measured before the donor takes one. Capacity limits outstanding
-- messages, not accepted sends over the whole turn as helpers drain.
def attempts (ready : Nat) := 4 * min 4 (ready / 8)
def left (ready accepted : Nat) := ready - 1 - accepted

theorem budget (ready n : Nat) (h : ready > 0) (hn : n ≤ attempts ready) :
    attempts ready ≤ 16 ∧ 1 + n + left ready n = ready := by
  unfold left
  unfold attempts at *
  omega

theorem popPossible (ready n : Nat) (hn : n < attempts ready) :
    0 < left ready n := by
  unfold left
  unfold attempts at hn
  omega

-- One Boolean per potential try_send. Later outcomes are ignored on
-- the first refusal. Both lists are top/first-sent first.
def send (due : List α) (results : List Bool) : List α × List α :=
  match due, results with
  | x :: xs, true :: more =>
    let (sent, rest) := send xs more
    (x :: sent, rest)
  | _, _ => ([], due)

theorem stop (x : α) (xs : List α) (more : List Bool) :
    send (x :: xs) (false :: more) = ([], x :: xs) := by
  simp [send]

theorem ordered (due : List α) (results : List Bool) :
    (send due results).1 ++ (send due results).2 = due ∧
    (send due results).1.length ≤ results.length := by
  induction results generalizing due with
  | nil => cases due <;> simp [send]
  | cons r rs ih =>
    cases due with
    | nil => simp [send]
    | cons x xs =>
      cases r
      · simp [send]
      · simp [send, (ih xs).1, (ih xs).2]

-- Connect the all-success native vectors to the recursive dispatch.
theorem allSent (n : Nat) (due : List α) (h : n ≤ due.length) :
    (send due (List.replicate n true)).1.length = n ∧
    (send due (List.replicate n true)).2.length = due.length - n := by
  induction n generalizing due with
  | zero => cases due <;> simp [send]
  | succ n ih =>
    cases due with
    | nil => simp at h
    | cons x xs =>
      simp only [List.length_cons, Nat.succ_le_succ_iff] at h
      simp [List.replicate_succ, send, (ih xs h).1, (ih xs h).2]

def main : IO Unit := do
  for ready in [1:129] do
    let n := attempts ready
    IO.println s!"{ready} {n} {left ready n}"
