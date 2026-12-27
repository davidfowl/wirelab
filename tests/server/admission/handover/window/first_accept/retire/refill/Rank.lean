import Std

namespace Rank

-- Encode the observed idle time and the watcher's ascending slot
-- traversal. Use mathematical integers here, never multiply native clocks.
def key (slots since place : Nat) := since * slots + place

theorem earlier (slots a b p q : Nat) (inRange : p < slots) (h : a < b) :
    key slots a p < key slots b q := by
  have step := Nat.mul_le_mul_right slots (show a + 1 ≤ b by omega)
  unfold key
  rw [Nat.add_mul, Nat.one_mul] at step
  omega

theorem tie (slots a p q : Nat) (h : p < q) : key slots a p < key slots a q := by
  unfold key
  omega

def pick (best : Nat) : List Nat → Nat
  | [] => best
  | x :: xs => pick (min best x) xs

theorem least (best : Nat) (xs : List Nat) :
    pick best xs ∈ best :: xs ∧ ∀ y ∈ best :: xs, pick best xs ≤ y := by
  induction xs generalizing best with
  | nil => simp [pick]
  | cons x xs ih =>
    obtain ⟨fromList, lower⟩ := ih (min best x)
    rw [pick]
    constructor
    · rcases List.mem_cons.mp fromList with eq | inTail
      · rw [eq]
        rcases Nat.le_total best x with a | b
        · simp [Nat.min_eq_left a]
        · simp [Nat.min_eq_right b]
      · simp [inTail]
    · intro y h
      have bound := lower (min best x) (by simp)
      simp only [List.mem_cons] at h
      rcases h with rfl | rfl | member
      · omega
      · omega
      · exact lower _ (by simp [member])

end Rank

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let best :: rest := (line.trim.splitOn " ").map String.toNat!
      | throw (IO.userError "empty cohort")
    IO.println (Rank.pick best rest)
