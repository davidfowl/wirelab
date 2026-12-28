import Std

def retained (capacity : Nat) (parked : Bool) : Nat :=
  if parked = true ∨ capacity > 512 then 0 else capacity

theorem workerBound (capacity : Nat) (parked : Bool) :
    retained capacity parked ≤ 512 := by
  unfold retained
  split <;> omega

theorem parkedOwns (capacity : Nat) : retained capacity true = 0 := by
  simp [retained]

theorem totalBound (workers : List (Nat × Bool)) :
    (workers.map (fun p => retained p.1 p.2)).sum ≤ workers.length * 512 := by
  induction workers with
  | nil => simp
  | cons x xs ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    have := workerBound x.1 x.2
    omega

def main : IO Unit := do
  for n in [0, 64, 128, 256, 511, 512, 513, 8192] do
    for p in [false, true] do
      IO.println s!"{n} {p} {retained n p}"
