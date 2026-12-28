import Std

def offers (ready : Nat) := min 4 (ready / 8)
def left (ready accepted : Nat) := ready - 1 - 4 * accepted

-- Readiness is sampled before the donor takes one. No other worker
-- may pop from the private stack until the last attempt is finished.
theorem budget (ready : Nat) (h : 0 < ready) :
    offers ready ≤ 4 ∧ 4 * offers ready ≤ 16 ∧
    1 + 4 * offers ready + left ready (offers ready) = ready := by
  unfold left offers
  omega

theorem step (ready offset accepted : Nat) (ok : Bool)
    (hoff : offset < offers ready) (ha : accepted ≤ offset) :
    let n := if ok then accepted + 1 else accepted
    4 ≤ left ready accepted ∧ n ≤ offset + 1 ∧
    1 + 4 * n + left ready n = ready := by
  unfold offers at hoff
  cases ok <;> simp [left] <;> omega

-- The list is in pop order (top first). Reverse before pushing back,
-- including after a partial pop on a short input.
def pushAll (stack popped : List α) :=
  popped.foldl (fun xs x => x :: xs) stack

theorem restore (popped rest : List α) :
    pushAll rest popped.reverse = popped ++ rest := by
  unfold pushAll
  induction popped with
  | nil => rfl
  | cons x xs ih => simp [List.foldl_append, ih]

theorem refuse (stack : List α) :
    pushAll (stack.drop 4) (stack.take 4).reverse = stack := by
  rw [restore, List.take_append_drop]

theorem transfer (stack : List α) (h : 4 ≤ stack.length)
    (distinct : stack.Nodup) :
    (stack.take 4).length = 4 ∧
    stack.take 4 ++ stack.drop 4 = stack ∧
    (stack.take 4 ++ stack.drop 4).Nodup := by
  rw [List.take_append_drop, List.length_take, Nat.min_eq_left h]
  exact ⟨rfl, rfl, distinct⟩

theorem visits (borrowed : Nat) (h : borrowed ≤ 4) : 4 + borrowed ≤ 8 := by
  omega

def main : IO Unit := do
  for ready in [1:129] do
    let count := offers ready
    IO.println s!"{ready} {count} {left ready count}"
