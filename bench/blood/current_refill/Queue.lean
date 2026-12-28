import Std

-- Once n sockets fit in k equal partitions, a full partition
-- still says nothing about free slots in the other partitions.
theorem localFloor (n localCount other capacity total : Nat)
    (count : localCount + other = n)
    (fit : other + capacity ≤ total) :
    capacity - (total - n) ≤ localCount := by omega

theorem limits (k total : Nat) (watches : k = 1 ∨ k = 2 ∨ k = 4)
    (size : total = 512 ∨ total = 1024) :
    k * (8 / k) = 8 ∧ k * (total / k) = total := by
  rcases watches with h|h|h <;> rcases size with s|s <;> subst k total <;> decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some (n :: k :: counts) := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected size, watch count and occupied partitions")
    let total := if n == 100 then 512 else 1024
    let cap := total / k
    unless [100,1000].contains n && [1,2,4].contains k && counts.length ≤ k &&
      counts.sum == n && counts.all (fun x => x > 0 && x ≤ cap && cap - (total - n) ≤ x) do
        throw (IO.userError "invalid partition")
    IO.println s!"{cap - (total - n)}"
