import Std

namespace StartupBudget

-- A rank bound on the slower clock counts the union of late launches.
-- Charging each marginal independently could allow twice as many misses.
abbrev Pair := Nat × Nat

def misses (xs : List Pair) (reply handler : Nat) : Nat :=
  (xs.filter fun x => decide (reply < x.1 ∨ handler < x.2)).length

theorem complement (xs : List Pair) (r h : Nat) :
    misses xs r h + (xs.filter fun p => decide (p.1 ≤ r ∧ p.2 ≤ h)).length = xs.length := by
  unfold misses
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    rcases x with ⟨a, b⟩
    simp only [List.filter_cons, List.length_cons, decide_eq_true_eq]
    split <;> split <;> try simp only [List.length_cons]
    all_goals omega

theorem joint (r h limit : Nat) :
    limit < max r h ↔ limit < r ∨ limit < h := by omega

theorem ranks (n : Nat) :
    (285 ≤ n ↔ 95 * 300 ≤ n * 100) ∧ (297 ≤ n ↔ 99 * 300 ≤ n * 100) := by omega

def accept (xs : List Pair) (warm : List Nat) : Bool :=
  decide (xs.length = 300 ∧ warm.length = 60 ∧
    misses xs 3000000 10000000 ≤ 150 ∧ misses xs 30000000 30000000 ≤ 15 ∧
    misses xs 100000000 100000000 ≤ 3 ∧
    ∀ p ∈ xs, p.1 < 1000000000 ∧ p.2 < 1000000000) &&
    warm.all (· < 1000000000)

end StartupBudget

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some ns := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected nanoseconds")
    if ns.length != 660 then throw (IO.userError "expected 300 pairs and 60 warmups")
    let values := ns.toArray
    let xs := (List.range 300).map fun i => (values[2*i]!, values[2*i+1]!)
    IO.println (StartupBudget.accept xs (ns.drop 600))
