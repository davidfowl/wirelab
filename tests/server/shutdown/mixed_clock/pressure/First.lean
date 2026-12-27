import Std

namespace First

structure Call where
  printing : Nat
  printed : Nat

-- Assume each complete line has one publication point inside its call,
-- and the order read from the FIFO is the publication order. Tied clock
-- samples allow either order. No claim about scheduler reachability.
def possible (x y : Call) : Prop :=
  ∃ a b : Nat, x.printing ≤ a ∧ a ≤ x.printed ∧
    y.printing ≤ b ∧ b ≤ y.printed ∧ a ≤ b

theorem feasible (x y : Call) :
    possible x y ↔ x.printing ≤ x.printed ∧ y.printing ≤ y.printed ∧ x.printing ≤ y.printed := by
  constructor
  · rintro ⟨a, b, ha, hb, hc, hd, he⟩
    omega
  · rintro ⟨hx, hy, h⟩
    exact ⟨x.printing, y.printed, Nat.le_refl _, hx, hy, Nat.le_refl _, h⟩

inductive Result where
  | impossible | forced | ambiguous

def classify (x y : Call) : Result :=
  if x.printing > x.printed ∨ y.printing > y.printed ∨ x.printing > y.printed then
    .impossible
  else if x.printed < y.printing then .forced else .ambiguous

theorem correct (x y : Call) :
    (classify x y = .impossible ↔ ¬ possible x y) ∧
    (classify x y = .forced ↔ possible x y ∧ ¬ possible y x) ∧
    (classify x y = .ambiguous ↔ possible x y ∧ possible y x) := by
  simp only [classify, feasible]
  split
  · simp; omega
  · split <;> simp <;> omega

-- Body delivery and report order are separate observations. In the
-- overlap, even a single common tick t can witness both FIFO orders
-- for the very same payload. The tie does not fix which line came first.
structure Observation where
  body : ByteArray
  firstX : Bool
  timeX : Nat
  timeY : Nat

def agrees (x y : Call) (o : Observation) : Prop :=
  x.printing ≤ o.timeX ∧ o.timeX ≤ x.printed ∧
  y.printing ≤ o.timeY ∧ o.timeY ≤ y.printed ∧
  (if o.firstX then o.timeX ≤ o.timeY else o.timeY ≤ o.timeX)

theorem overlap (x y : Call) (body : ByteArray) (h : classify x y = .ambiguous) :
    ∃ t : Nat, agrees x y ⟨body, true, t, t⟩ ∧ agrees x y ⟨body, false, t, t⟩ := by
  have both := (correct x y).2.2.mp h
  simp only [feasible] at both
  refine ⟨max x.printing y.printing, ?_⟩
  simp [agrees]
  omega

end First

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b, c, d] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected four natural timestamps")
    match First.classify ⟨a, b⟩ ⟨c, d⟩ with
    | .impossible => throw (IO.userError "inconsistent FIFO publication brackets")
    | .forced => IO.println "forced"
    | .ambiguous => IO.println "ambiguous"
