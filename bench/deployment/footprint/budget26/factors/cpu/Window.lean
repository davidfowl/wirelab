import Std

namespace Window

-- Both endpoints use the same unknown offset. The inner pair fits
-- inside every possible window, and the outer pair encloses all of them.
abbrev brackets (lo hi b e t0 t1 t2 t3 : Nat) : Prop :=
  lo ≤ hi ∧ t0 ≤ lo + b ∧ hi + b ≤ t1 ∧ t1 ≤ t2 ∧ t2 ≤ lo + e ∧ hi + e ≤ t3

def bounds (c0 c1 c2 c3 : Nat) : Nat × Nat := (c2 - c1, c3 - c0)

-- One cumulative process clock, with no reset or change of process.
-- Parallel threads can accumulate more CPU time than elapsed wall time.
theorem enclose (cpu : Nat → Nat) (mono : ∀ x y, x ≤ y → cpu x ≤ cpu y)
    (lo hi o b e t0 t1 t2 t3 : Nat) (offset : lo ≤ o ∧ o ≤ hi)
    (stamp : brackets lo hi b e t0 t1 t2 t3) :
    let limits := bounds (cpu t0) (cpu t1) (cpu t2) (cpu t3)
    limits.1 ≤ cpu (o + e) - cpu (o + b) ∧
    cpu (o + e) - cpu (o + b) ≤ limits.2 := by
  unfold brackets at stamp
  have outerStart := mono t0 (o + b) (by omega)
  have innerStart := mono (o + b) t1 (by omega)
  have innerEnd := mono t2 (o + e) (by omega)
  have outerEnd := mono (o + e) t3 (by omega)
  dsimp only [bounds]
  omega

end Window

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [lo, hi, b, e, t0, t1, t2, t3, c0, c1, c2, c3] := words.mapM String.toNat?
      | throw (IO.userError "expected lo hi b e t0 t1 t2 t3 c0 c1 c2 c3")
    unless Window.brackets lo hi b e t0 t1 t2 t3 do
      throw (IO.userError "invalid clock brackets")
    unless c0 ≤ c1 ∧ c1 ≤ c2 ∧ c2 ≤ c3 do
      throw (IO.userError "decreasing CPU counter")
    let (lower, upper) := Window.bounds c0 c1 c2 c3
    IO.println s!"{lower} {upper}"
