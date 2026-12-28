import Std

namespace LocalPop

def quick (cost offers ready : Nat) : Bool :=
  decide (cost ≤ 50000 ∧ offers = 0 ∧ 0 < ready)

def take (cost offers : Nat) (due : List Nat) : Option (Nat × List Nat) :=
  if quick cost offers due.length then
    match due with
    | [] => none
    | x :: xs => some (x, xs)
  else none

-- Lists here have the next pop first. Blood pops the end of a vector.
theorem retainsTail (cost offers guest : Nat) (due tail : List Nat)
    (h : take cost offers due = some (guest, tail)) :
    cost ≤ 50000 ∧ offers = 0 ∧ due = guest :: tail := by
  cases due with
  | nil => simp [take, quick] at h
  | cons x xs =>
    by_cases p : cost ≤ 50000 ∧ offers = 0
    · simp [take, quick, p.1, p.2] at h
      exact ⟨p.1, p.2, by rw [h.1, h.2]⟩
    · simp [take, quick, p] at h

theorem nextVisible (cost x y : Nat) (xs : List Nat)
    (low : cost ≤ 50000) (distinct : (x :: y :: xs).Nodup) :
    take cost 0 (x :: y :: xs) = some (x, y :: xs) ∧ x ≠ y := by
  simp [take, quick, low]
  exact fun eq => (List.nodup_cons.mp distinct).1 (by simp [eq])

end LocalPop

def main : IO Unit := do
  for cost in [0, 49999, 50000, 50001] do
    for offers in [0, 1, 4] do
      for ready in [0, 1, 2, 128] do
        IO.println s!"{cost} {offers} {ready} {LocalPop.quick cost offers ready}"
