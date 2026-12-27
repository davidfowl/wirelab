import Std

namespace Collection

-- The due vector is stored bottom first. The native loop carries
-- the displaced identity through every existing position.
def push (incoming : Nat) : List Nat → List Nat
  | [] => [incoming]
  | h :: t => incoming :: push h t

theorem contents (incoming : Nat) (due : List Nat) :
    push incoming due = incoming :: due := by
  induction due generalizing incoming with
  | nil => rfl
  | cons h t ih => simp [push, ih]

def collect (leader : Nat) (joined : List Nat) :=
  joined.foldl (fun due incoming => push incoming due) [leader]

theorem steps (due joined : List Nat) :
    (joined.foldl (fun acc x => push x acc) due).reverse =
      due.reverse ++ joined := by
  induction joined generalizing due with
  | nil => simp
  | cons h t ih =>
    rw [List.foldl_cons, ih, contents, List.reverse_cons]
    simp

theorem order (leader : Nat) (joined : List Nat) :
    (collect leader joined).reverse = leader :: joined := by
  unfold collect
  rw [steps]
  simp

theorem room (leader : Nat) (joined : List Nat) (bounded : joined.length ≤ 7) :
    (collect leader joined).length ≤ 8 := by
  have eq := congrArg List.length (order leader joined)
  simp at eq
  omega

-- Iterating only through the held prefix leaves the old leader
-- displaced on the first join, since that prefix is still empty.
example : ([5, 3] : List Nat).reverse ≠ (collect 5 [3]).reverse := by decide

end Collection

def main : IO Unit := do
  for leader in [5, 0] do
    let schedule := if leader == 5 then [3, 7, 2, 6, 1, 4, 0] else [7, 6, 5, 4, 3, 2, 1]
    for n in [1:8] do
      let stack := Collection.collect leader (schedule.take n)
      IO.println (String.intercalate " " (stack.map toString))
