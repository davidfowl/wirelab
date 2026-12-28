import Std

namespace Credit

-- Observe Available after each equal-sized decoded upload, with no
-- intervening release. Addition checks each debit without Nat truncation.
def debits (size free : Nat) : List Nat → Bool
  | [] => true
  | next :: rest => free == size + next && debits size next rest

theorem conservation (size free : Nat) (xs : List Nat) (ok : debits size free xs) :
    size * xs.length + xs.getLastD free = free := by
  induction xs generalizing free with
  | nil => simp
  | cons next rest ih =>
    simp [debits] at ok
    have balance := ih next ok.2
    rw [List.getLastD_cons, List.length_cons, Nat.mul_succ]
    omega

structure Wave where
  size : Nat
  initial : Nat
  after : List Nat
  held : Nat
  refused : Nat
  health : Nat
  returned : Nat

def valid (w : Wave) : Bool :=
  w.initial == w.size * w.after.length && debits w.size w.initial w.after &&
  w.held == 0 && w.refused == w.held && w.health == w.held && w.returned == w.initial

-- Only net changes at the marked instants are observable. Neither
-- temporary releases nor the interleavings between samples are checked.
def reserved (w : Wave) := w.initial - w.after.getLastD w.initial
def released (w : Wave) := w.returned - w.health

theorem complete (w : Wave) (ok : valid w) :
    w.after.getLastD w.initial = 0 ∧ reserved w = w.size * w.after.length ∧
    released w = reserved w := by
  simp [valid] at ok
  obtain ⟨⟨⟨⟨⟨full, history⟩, held⟩, refused⟩, health⟩, returned⟩ := ok
  have balance := conservation w.size w.initial w.after history
  unfold reserved released
  omega

-- Retained pages lie outside the credit contract. These are two possible
-- extensions of one observation, not a claim that either occurred on a host.
structure Snapshot where
  available : Nat
  retainedBytes : Nat

theorem indistinguishable (w : Wave) (ok : valid w) (positive : 0 < w.initial) :
    ∃ a b : Snapshot, a.available = w.initial ∧ b.available = a.available ∧
      a.retainedBytes = 0 ∧ b.retainedBytes = w.initial ∧ a.retainedBytes ≠ b.retainedBytes := by
  simp [valid] at ok
  exact ⟨⟨w.returned, 0⟩, ⟨w.returned, w.initial⟩, ok.2, rfl, rfl, rfl, Nat.ne_of_lt positive⟩

end Credit

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some (size :: initial :: rest) := words.mapM String.toNat?
      | throw (IO.userError "expected natural byte counts")
    let [held, refused, health, returned] := rest.drop 8
      | throw (IO.userError "expected eight uploads and four subsequent observations")
    let w : Credit.Wave := ⟨size, initial, rest.take 8, held, refused, health, returned⟩
    unless (size == 1048576 || size == 16777216) && Credit.valid w do
      throw (IO.userError "invalid upload credit history")
    IO.println s!"{Credit.reserved w} {Credit.released w}"
