import Std

-- The parser consumed exactly the header, then a separate operation
-- consumed body bytes. Only the latest unread suffix follows the header.
def replay (snapshot afterParse unread : List UInt8) : List UInt8 :=
  snapshot.take (snapshot.length - afterParse.length) ++ unread

theorem preserve (head body pipeline extra : List UInt8) :
    replay (head ++ (body ++ pipeline)) (body ++ pipeline) (pipeline ++ extra) =
      head ++ (pipeline ++ extra) := by
  unfold replay
  rw [List.length_append, Nat.add_sub_cancel, List.take_left]

def remaining (capacity : Nat) : Nat :=
  if capacity ≤ 512 then capacity else 0

theorem payload (workers : List Nat) :
    (workers.map remaining).sum ≤ workers.length * 512 := by
  induction workers with
  | nil => simp
  | cons x xs ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    unfold remaining at *
    split <;> omega

def main : IO Unit := do
  for n in [64, 511, 512, 513, 8192] do
    for tail in [0, 1, 37] do
      let bytes := replay [65, 66, 67, 68] [67, 68] (List.replicate tail 69)
      IO.println s!"{n} {tail} {remaining n} {bytes.length}"
