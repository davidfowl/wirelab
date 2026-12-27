import Std

namespace Gates

-- Exact nonnegative fractions. Each round has equal weight, regardless
-- of its CPU cost. Assume matched work, correct counters and pairing.
structure Ratio where
  n : Nat
  d : Nat
  pos : 0 < d

def le (a b : Ratio) := decide (a.n * b.d ≤ b.n * a.d)

theorem sorted (xs : List Ratio) :
    (xs.mergeSort le).Pairwise (fun a b => le a b = true) ∧
    (xs.mergeSort le).Perm xs := by
  refine ⟨List.sorted_mergeSort ?_ ?_ xs, List.mergeSort_perm xs le⟩
  · intro a b c ab bc
    simp only [le, decide_eq_true_eq] at *
    apply (Nat.mul_le_mul_right_iff b.pos).mp
    calc
      _ = a.n * b.d * c.d := by ac_rfl
      _ ≤ b.n * a.d * c.d := Nat.mul_le_mul_right _ ab
      _ = b.n * c.d * a.d := by ac_rfl
      _ ≤ c.n * b.d * a.d := Nat.mul_le_mul_right _ bc
      _ = _ := by ac_rfl
  · intro a b
    simp only [le, Bool.or_eq_true, decide_eq_true_eq]
    exact Nat.le_total _ _

def add (a b : Ratio) : Ratio :=
  ⟨a.n * b.d + b.n * a.d, a.d * b.d, Nat.mul_pos a.pos b.pos⟩

def half (v : Ratio) : Ratio := ⟨v.n, 2 * v.d, Nat.mul_pos (by decide) v.pos⟩

-- For six ordered ratios, the median is half the sum of ranks 3 and 4.
def cpu (xs : List Ratio) : Bool :=
  match xs.mergeSort le with
  | [_, _, a, b, _, _] => decide (a.n * b.d + b.n * a.d ≤ 2 * (a.d * b.d))
  | _ => false

theorem median (xs : List Ratio) (u v a b w z : Ratio)
    (order : xs.mergeSort le = [u, v, a, b, w, z]) :
    (cpu xs = true ↔ le (half (add a b)) ⟨1, 1, by decide⟩ = true) ∧
    (cpu xs = true ↔ le (add a b) ⟨2, 1, by decide⟩ = true) := by
  simp [cpu, order, le, half, add]

structure Round where
  ratio : Ratio
  stock : Nat
  candidate : Nat
  again : Nat

def memory (rs : List Round) :=
  rs.length == 6 && rs.all (fun r => decide (r.candidate < r.stock ∧ r.candidate < r.again))

theorem strict (rs : List Round) :
    memory rs = true ↔ rs.length = 6 ∧ ∀ r ∈ rs, r.candidate < r.stock ∧ r.candidate < r.again := by
  simp [memory, List.all_eq_true]

-- Three 5/10 and three 2/1 ratios fail even though pooling costs passes.
private def low : Ratio := ⟨10, 20, by decide⟩
private def high : Ratio := ⟨4, 2, by decide⟩
#guard !cpu [high, low, high, low, high, low] && 3 * (5+2) < 3 * (10+1)

-- Equality passes for CPU. A single tie disqualifies the memory result.
#guard cpu (List.replicate 6 ⟨2, 2, by decide⟩)
example : memory (⟨low, 8, 7, 7⟩ :: List.replicate 5 ⟨low, 8, 7, 9⟩) = false := by decide

def parse (line : String) : IO Round := do
  let some [a,c,b,x,y,z] := (line.trim.splitOn " ").mapM String.toNat?
    | throw (IO.userError "expected stock, candidate, repeat for CPU then PSS")
  if h : 0 < a ∧ 0 < c ∧ 0 < b ∧ 0 < x ∧ 0 < y ∧ 0 < z then
    return ⟨⟨2 * c, a + b, by omega⟩, x, y, z⟩
  throw (IO.userError "expected positive counters")

end Gates

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let first ← Gates.parse line
    let rest ← (List.range 5).mapM fun _ => do Gates.parse (← input.getLine)
    let rs := first :: rest
    IO.println s!"{Gates.cpu (rs.map Gates.Round.ratio)} {Gates.memory rs}"
