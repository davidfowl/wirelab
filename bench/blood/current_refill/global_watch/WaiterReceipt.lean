import Std

-- Absolute nanoseconds on a common clock. first is the earliest final
-- suffix attempt. write is the pre-send mark or first when unmarked.
-- Receipt belongs to the inclusive [lo, hi] interval.
structure Marks where
  start : Nat
  first : Nat
  write : Nat
  lo : Nat
  hi : Nat
  verified : Nat

def ordered (m : Marks) : Bool :=
  decide (m.start ≤ m.first ∧ m.first ≤ m.write ∧ m.write ≤ m.lo ∧
          m.lo ≤ m.hi ∧ m.hi ≤ m.verified)

def classify (m : Marks) : String :=
  if m.verified - m.start < 1000000000 then "timely"
  else if m.first - m.start ≥ 1000000000 then "lateSuffix"
  else if m.lo - m.start ≥ 1000000000 then "lateReceipt"
  else if m.hi - m.start < 1000000000 then "lateCheck"
  else "uncertain"

-- Both elapsed pieces are bounded even when the exact receipt is unknown.
theorem bounds (m : Marks) (r : Nat) (h : ordered m = true)
    (inside : m.lo ≤ r ∧ r ≤ m.hi) :
    m.write ≤ r ∧ r ≤ m.verified ∧
    m.lo - m.start ≤ r - m.start ∧ r - m.start ≤ m.hi - m.start ∧
    m.verified - m.hi ≤ m.verified - r ∧ m.verified - r ≤ m.verified - m.lo ∧
    m.verified - m.start = (r - m.start) + (m.verified - r) := by
  simp only [ordered, decide_eq_true_eq] at h
  omega

theorem meaning (m : Marks) (r : Nat) (h : ordered m = true)
    (inside : m.lo ≤ r ∧ r ≤ m.hi) :
    let edge := m.start + 1000000000
    (classify m = "timely" ↔ m.verified < edge) ∧
    (classify m = "lateSuffix" → edge ≤ m.first ∧ edge ≤ r) ∧
    (classify m = "lateReceipt" → m.first < edge ∧ edge ≤ r ∧ edge ≤ m.verified) ∧
    (classify m = "lateCheck" → r < edge ∧ edge ≤ m.verified) ∧
    (classify m = "uncertain" ↔ m.lo < edge ∧ edge ≤ m.hi) := by
  simp only [ordered, decide_eq_true_eq] at h
  unfold classify
  repeat' first | split | (simp <;> omega)

-- Both the last on-time nanosecond and equality (a miss) remain
-- possible. No conclusion about which event caused the delay follows.
theorem ambiguous (m : Marks) (h : ordered m = true) (u : classify m = "uncertain") :
    let edge := m.start + 1000000000
    m.lo ≤ edge - 1 ∧ edge - 1 ≤ m.hi ∧ m.lo ≤ edge ∧ edge ≤ m.hi ∧
    edge - 1 - m.start < 1000000000 ∧ edge - m.start = 1000000000 := by
  have ord := h
  simp only [ordered, decide_eq_true_eq] at ord
  have := (meaning m m.lo h ⟨Nat.le_refl m.lo, by omega⟩).2.2.2.2.mp u
  omega

def grade (arg : String) : IO String := do
  let some [start, first, write, lo, hi, verified] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected six natural nanosecond timestamps")
  let m : Marks := ⟨start, first, write, lo, hi, verified⟩
  unless ordered m do throw (IO.userError "unordered receipt marks")
  return classify m

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing receipt marks")
  let rows ← args.mapM grade
  for row in rows do IO.println row
