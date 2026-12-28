import Std

namespace Sensitivity

-- Each batch covers equal work on three launches. Compare twice shipping
-- CPU with the sum of both direct controls, pooling counters before division.
structure Batch where
  direct : Nat
  shipping : Nat
  again : Nat

def num (xs : List Batch) := (xs.map fun x => 2 * x.shipping).sum
def den (xs : List Batch) := (xs.map fun x => x.direct + x.again).sum

def robust (xs : List Batch) : Bool :=
  let n := num xs
  let d := den xs
  xs.all fun x => decide (n + (x.direct + x.again) ≤ d + 2 * x.shipping)

private theorem sumAppend (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [ih, Nat.add_assoc]

theorem omitOne (xs : List Batch) :
    robust xs = true ↔ ∀ (pre : List Batch) (x : Batch) (post : List Batch),
      xs = pre ++ [x] ++ post → num (pre ++ post) ≤ den (pre ++ post) := by
  simp only [robust, List.all_eq_true, decide_eq_true_eq]
  constructor
  · intro h pre x post eq
    subst xs
    have t := h x (by simp)
    simp [num, den, sumAppend] at t ⊢
    omega
  · intro h x hx
    obtain ⟨pre, post, eq⟩ := List.append_of_mem hx
    have t := h pre x post (by simpa using eq)
    rw [eq]
    simp [num, den, sumAppend] at t ⊢
    omega

#guard robust (List.replicate 6 ⟨1, 2, 3⟩)
-- Aggregate tie, but omitting the sole saving exposes a regression.
#guard !robust (⟨6, 1, 6⟩ :: List.replicate 5 ⟨1, 2, 1⟩)

def parse (line : String) : IO Batch := do
  let some [a,b,c] := (line.trim.splitOn " ").mapM String.toNat?
    | throw (IO.userError "expected direct shipping repeat")
  if a == 0 || b == 0 || c == 0 then throw (IO.userError "expected positive counters")
  return ⟨a,b,c⟩

end Sensitivity

def main : IO Unit := do
  let input ← IO.getStdin
  for _ in [:3] do
    let xs ← (List.range 6).mapM fun _ => do Sensitivity.parse (← input.getLine)
    IO.println (Sensitivity.robust xs)
  unless (← input.getLine).isEmpty do throw (IO.userError "expected three groups of six")
