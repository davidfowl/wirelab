import Std

-- In the order exposed by pop_due. Only a complete pair permits the
-- next attempt. The snapshot is protected only during these two pops.
def popTwo (xs : List Nat) := (xs.take 2, xs.drop 2)

theorem partition (xs : List Nat) :
    (popTwo xs).1 ++ (popTwo xs).2 = xs ∧ (popTwo xs).1.length ≤ 2 := by
  simp [popTwo, Nat.min_le_left]

theorem bound (calls : List (List Nat)) (limit : calls.length ≤ 4) :
    (calls.map (fun xs => (popTwo xs).1.length)).sum ≤ 8 := by
  suffices h : (calls.map (fun xs => (popTwo xs).1.length)).sum ≤ 2 * calls.length by omega
  clear limit
  induction calls with
  | nil => simp
  | cons xs rest ih =>
    have small := (partition xs).2
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    omega
