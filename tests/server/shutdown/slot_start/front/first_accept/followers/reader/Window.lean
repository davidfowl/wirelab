import Std

namespace Window

-- One reader thread, integer nanoseconds. The sample window encloses the
-- server's write start through client receipt. CPU and runnable wait are
-- assumed additive and disjoint within each part. Other time is allowed.
abbrev feasible (elapsed span cpu wait : Nat) : Prop :=
  span ≤ elapsed ∧ cpu + wait ≤ elapsed

def split (elapsed span cpu wait cpuIn waitIn : Nat) : Prop :=
  span ≤ elapsed ∧ cpuIn ≤ cpu ∧ waitIn ≤ wait ∧ cpuIn + waitIn ≤ span ∧
  (cpu - cpuIn) + (wait - waitIn) ≤ elapsed - span

-- Natural subtraction clamps the lower bound to zero.
def bounds (elapsed span charge : Nat) : Nat × Nat :=
  (charge - (elapsed - span), min charge span)

def within (elapsed span charge inside : Nat) : Prop :=
  (bounds elapsed span charge).1 ≤ inside ∧ inside ≤ (bounds elapsed span charge).2

theorem sound {e s c w x y : Nat} (h : split e s c w x y) :
    feasible e s c w ∧ within e s w y ∧ within e s c x ∧ within e s (c + w) (x + y) := by
  simp only [split, feasible, within, bounds] at *
  omega

-- Every point in each interval is achievable with the other total fixed.
-- This does not make arbitrary pairs of CPU and wait bounds simultaneous.
theorem waitRange {e s c w y : Nat} (h : feasible e s c w) :
    (∃ x, split e s c w x y) ↔ within e s w y := by
  constructor
  · rintro ⟨x, ok⟩
    exact (sound ok).2.1
  · intro ok
    refine ⟨min c (s - y), ?_⟩
    simp only [split, feasible, within, bounds] at *
    omega

theorem cpuRange {e s c w x : Nat} (h : feasible e s c w) :
    (∃ y, split e s c w x y) ↔ within e s c x := by
  rw [← waitRange (c := w) (by simpa [feasible, Nat.add_comm] using h)]
  simp only [split, Nat.add_comm, and_comm, and_left_comm, and_assoc]

theorem combinedRange {e s c w total : Nat} (h : feasible e s c w) :
    (∃ x y, split e s c w x y ∧ x + y = total) ↔ within e s (c + w) total := by
  constructor
  · rintro ⟨x, y, ok, rfl⟩
    exact (sound ok).2.2.2
  · intro ok
    refine ⟨min c total, total - c, ?_⟩
    simp only [split, feasible, within, bounds] at *
    omega

theorem allWaitOutside {e s c w : Nat} (h : feasible e s c w) :
    (∃ x, split e s c w x 0) ↔ w ≤ e - s := by
  rw [waitRange h]
  simp [within, bounds, Nat.sub_eq_zero_iff_le]

-- Identical totals, wait equal to the span, either zero or all wait inside.
example : split 10 4 2 4 2 0 ∧ split 10 4 2 4 0 4 := by simp [split]

end Window

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [e, s, c, w] := (arg.splitOn ",").mapM String.toNat?
      | IO.println "invalid"
        continue
    if Window.feasible e s c w then
      let pairs := [w, c, c + w].map (Window.bounds e s)
      IO.println (String.intercalate " " (pairs.map fun (lo, hi) => s!"{lo} {hi}"))
    else IO.println "invalid"
