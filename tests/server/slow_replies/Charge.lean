import Std

namespace Waiting

-- Charges are in increasing order of deadline. No intervening release
-- or additional reservations during this serial admission.
def trim (limit : Nat) : List Nat → Nat
  | [] => 0
  | x :: xs => if x + xs.sum ≤ limit then 0 else trim limit xs + 1

-- Taking the shortest prefix that restores the budget both preserves
-- the largest possible suffix and charges every byte in that suffix.
theorem exact (limit : Nat) (xs : List Nat) :
    (xs.drop (trim limit xs)).sum ≤ limit ∧
      ∀ k < trim limit xs, limit < (xs.drop k).sum := by
  induction xs with
  | nil => simp [trim]
  | cons x xs ih =>
    rw [trim]
    split
    · rename_i fits
      simpa using fits
    · rename_i over
      constructor
      · simpa using ih.1
      · intro k h
        cases k with
        | zero => simpa using Nat.lt_of_not_ge over
        | succ k => simpa using ih.2 k (Nat.lt_of_succ_lt_succ h)

-- Bodies alone can be an exact fit. Any positive envelope then
-- forces another removal, even without counting socket allocations.
theorem envelope (limit bodies headers : Nat) (full : bodies = limit)
    (hasHead : 0 < headers) : limit < bodies + headers := by omega

end Waiting

def main (args : List String) : IO Unit := do
  for row in args do
    let some (limit :: charges) := (row.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected limit and charges")
    IO.println (Waiting.trim limit charges)
