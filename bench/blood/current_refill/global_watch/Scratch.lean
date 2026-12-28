import Std

-- Length and capacity are byte counts from a worker returning a visit.
def reuse (n cap : Nat) : Bool := decide (n = 0 ∧ cap > 0 ∧ cap ≤ 8192)

def charge (p : Nat × Nat) : Nat := if reuse p.1 p.2 then p.2 else 0

theorem empty (n cap : Nat) (t : reuse n cap = true) : n = 0 := by
  simp [reuse] at t
  exact t.1

theorem each (p : Nat × Nat) : charge p ≤ 8192 := by
  unfold charge
  split
  · next h =>
      simp [reuse] at h
      exact h.2.2
  · omega

theorem workers (xs : List (Nat × Nat)) :
    (xs.map charge).sum ≤ xs.length * 8192 := by
  induction xs with
  | nil => simp
  | cons p xs ih =>
    have h := each p
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    omega

theorem eight (xs : List (Nat × Nat)) (h : xs.length ≤ 8) :
    (xs.map charge).sum ≤ 65536 := by
  have bound := workers xs
  omega

def main : IO Unit := do
  for n in [0, 1, 8192] do
    for cap in [0, 1, 8191, 8192, 8193, 16384] do
      if n ≤ cap then
        IO.println s!"{n} {cap} {reuse n cap}"
