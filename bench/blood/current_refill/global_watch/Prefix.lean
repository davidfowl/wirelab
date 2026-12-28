import Std

-- The helper is invoked only for a saved allocation from park_prefix.
def fits (n cap : Nat) : Bool :=
  decide (n > 0 ∧ cap > 8192 ∧ n ≤ cap - 8192)

theorem room (n cap : Nat) :
    fits n cap = true ↔ 0 < n ∧ n + 8192 ≤ cap := by
  simp [fits]
  omega

def held (cap : Nat) := if cap ≤ 16384 then cap else 0

theorem budget (workers : List Nat) :
    (workers.map held).sum ≤ workers.length * 16384 := by
  induction workers with
  | nil => simp
  | cons cap rest ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    unfold held at *
    split <;> omega

-- The worker copies the old head before clearing. A different connection
-- can subsequently take the allocation. Its logical contents start empty.
def park (rx : List UInt8) := (rx, ([] : List UInt8))
def resume (head spare : List UInt8) (cap : Nat) :=
  if fits head.length cap then spare ++ head else head

theorem distinct (a b : List UInt8) (cap : Nat) :
    (park a).1 = a ∧ resume b (park a).2 cap = b := by
  simp [park, resume]

def main : IO Unit := do
  for n in [0, 1, 2, 8191, 8192, 8193] do
    for cap in [0, 8191, 8192, 8193, 16383, 16384] do
      IO.println s!"{n} {cap} {fits n cap}"
