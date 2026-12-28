import Std

-- A single busy registration set cannot borrow another watch's workers.
-- This bounds eligible request workers, not execution time or CPU usage.
theorem partition (k workers : Nat) (sets : k = 1 ∨ k = 2 ∨ k = 4)
    (total : workers = 4 ∨ workers = 8) :
    k * (workers / k) = workers ∧ k * (1024 / k) = 1024 ∧
    (k > 1 → workers / k < workers) := by
  rcases sets with hk|hk|hk <;> rcases total with hw|hw <;> subst k workers <;> decide

theorem room (seen rest cap : Nat) (all : seen + rest = 1000)
    (other : rest + cap ≤ 1024) (width : 256 ≤ cap) :
    232 ≤ seen := by omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some (k :: workers :: single :: fields) := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected allocation and observed counts")
    let warm := fields.take k
    let active := fields.drop k
    unless [1,2,4].contains k && [4,8].contains workers &&
        fields.length = k * 2 && warm.sum = 1000 && active.sum = 100 &&
        warm.all (fun x => 232 ≤ x && x ≤ 1024 / k) &&
        (warm.zip active).all (fun (w,a) => a ≤ w) do
      throw (IO.userError "inconsistent occupancy")
    let eligible := (active.filter (· > 0)).length * (workers / k)
    unless (single = 1 && active.contains 100 && eligible = workers / k) ||
        (single = 0 && active.all (fun x => x * k = 100) && eligible = workers) do
      throw (IO.userError "inconsistent selection")
    IO.println s!"{eligible}"
