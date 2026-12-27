import Std

-- Signed tenths of KiB. Zero is still within the unchanged limit.
def excess (a b : Int) := 10 * b - 11 * a

theorem passes (a b : Nat) :
    excess a b ≤ 0 ↔ 10 * b ≤ 11 * a := by
  unfold excess
  omega

-- Removing the same number of KiB at both endpoints makes this
-- relative criterion *harder*. A later-only subtraction misses that.
theorem constant (a b h : Int) :
    excess (a - h) (b - h) = excess a b + h := by
  unfold excess
  omega

theorem improves (a b first last : Int) :
    excess (a - first) (b - last) < excess a b ↔ 11 * first < 10 * last := by
  unfold excess
  omega

-- x,y are the independent disabled run. A change away from the
-- subtraction projection need not be a cost of page policy alone.
theorem balance (a b first last x y : Int) :
    excess x y = excess a b - excess first last +
      excess (x - (a - first)) (y - (b - last)) := by
  unfold excess
  omega

-- One interval from zero to the first rollup completion, then
-- one per subsequent observation. The raw timestamps are not
-- retained, so this is a necessary condition only.
theorem coverage (intervals : List Nat) (gap : Nat)
    (bounded : ∀ t ∈ intervals, t ≤ gap) :
    intervals.sum ≤ intervals.length * gap := by
  induction intervals with
  | nil => simp
  | cons t more ih =>
    have h := bounded t (by simp)
    have rest := ih (fun v hv => bounded v (by simp [hv]))
    simp only [List.sum_cons, List.length_cons, Nat.succ_mul]
    omega

example : excess 3000 3250 ≤ 0 ∧ excess (3000-2048) (3250-2048) > 0 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b, h, k, x, y] := (arg.splitOn ",").mapM String.toInt?
      | throw (IO.userError "expected two resident, two huge and two control readings")
    let projected := excess (a-h) (b-k)
    let residual := excess (x-(a-h)) (y-(b-k))
    IO.println s!"{excess a b} {projected} {residual} {excess x y}"
