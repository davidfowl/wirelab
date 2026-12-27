import Std

namespace Churn

-- Count actual slot changes, not client intentions. Initially 512 original
-- peers occupy the listener. A is the size of the wave. New clients keep
-- their places, and only originals depart voluntarily or retire silently.
-- The indices are originals left, arrivals admitted, departures, retirements.
-- late=true restricts departures to after all A admissions.
inductive Wave (single : Bool) (A : Nat) (late : Bool) : Nat → Nat → Nat → Nat → Prop where
  | start : Wave single A late 512 0 0 0
  | leave : Wave single A late (o+1) a d r → (late = true → a = A) → Wave single A late o a (d+1) r
  | admit : Wave single A late o a d r → a < A → o + a < 512 →
      Wave single A late o (a+1) d r
  | retire : Wave single A late (o+1) a d r → a < A →
      (single = true → o + 1 + a = 512) → Wave single A late o a d (r+1)

-- With single=true another retirement requires a full room again.
-- The accounting also covers a watcher retiring several peers in a batch.
theorem occupancy (w : Wave single A late o a d r) :
    o + d + r = 512 ∧ o + a ≤ 512 := by
  induction w <;> omega

-- After all A admissions, F extra accepts restore full occupancy.
-- The lower bound already holds before any of those refills.
theorem accounting (w : Wave single A late o A D R) (departures : D ≤ A) :
    A - D ≤ R ∧ ∀ F : Nat, o + A + F = 512 ↔ R - (A - D) = F := by
  have h := occupancy w
  constructor
  · omega
  · intro F
    omega

-- A retirement can spend at most one place ahead of admissions. Any
-- voluntary departures that already freed places reduce the need.
theorem singleBound (w : Wave true A late o a d r) :
    r ≤ a + 1 ∧ r ≤ A := by
  induction w with
  | retire prev demand full ih =>
    have h := occupancy prev
    have := full rfl
    omega
  | _ => omega

-- With late=true no departure can free a place before all A admissions.
theorem lateBound (w : Wave true A true o a d r) :
    a ≤ r ∧ (a < A → d = 0) := by
  induction w with
  | admit prev demand vacancy ih =>
    have h := occupancy prev
    omega
  | leave _ afterAll _ =>
    have := afterAll rfl
    omega
  | _ => omega

theorem lateRefills (w : Wave true A true o A D R) (full : o + A + F = 512) :
    R = A ∧ F = D := by
  have := occupancy w
  have hi := singleBound w
  have lo := lateBound w
  omega

-- Necessary count checks only. The caller establishes direct socket
-- ownership, no unrelated changes and the order of observed events.
def compatible (A D R F : Nat) (single late : Bool) : Bool :=
  decide (D ≤ A ∧ D + R ≤ 512 ∧ A - D ≤ R ∧ R - (A - D) = F ∧
    (A = 0 → R = 0) ∧ (single = true → R ≤ A) ∧
    (single = true → late = true → R = A ∧ F = D))

theorem necessary (w : Wave single A late o A D R) (departures : D ≤ A)
    (full : o + A + F = 512) : compatible A D R F single late = true := by
  have empty : A = 0 → R = 0 := by
    suffices all : ∀ {x y z k}, Wave single A late x y z k → A = 0 → k = 0 from all w
    intro x y z k trace
    induction trace <;> omega
  have counts := occupancy w
  have hi : single = true → R ≤ A := by
    rintro rfl
    exact (singleBound w).2
  have order : single = true → late = true → R = A ∧ F = D := by
    rintro rfl rfl
    exact lateRefills w full
  simp only [compatible, decide_eq_true_eq]
  exact ⟨departures, by omega, by omega, by omega, empty, hi, order⟩

def check : List Nat → IO Unit
  | [] => pure ()
  | a :: d :: r :: f :: s :: l :: rest => do
    unless s ≤ 1 ∧ l ≤ 1 ∧ compatible a d r f (s == 1) (l == 1) do
      throw (IO.userError s!"incompatible wave {a} {d} {r} {f} {s} {l}")
    check rest
  | _ => throw (IO.userError "expected A D R F single late")

-- Two queued, one voluntary departure. If it frees a slot before the
-- first admission, one silent retirement suffices and no refill is needed.
example : Wave true 2 false 510 2 1 1 ∧ 510 + 2 + 0 = 512 := by
  refine ⟨.admit (.retire (.admit (.leave .start ?_) ?_ ?_) ?_ ?_) ?_ ?_, rfl⟩ <;> decide

-- If it frees a slot after both admissions, each retirement saw a full
-- listener and a waiter. The late departure still leaves one extra vacancy.
example : Wave true 2 true 509 2 1 2 ∧ 509 + 2 + 1 = 512 := by
  refine ⟨.leave (.admit (.retire (.admit (.retire .start ?_ ?_) ?_ ?_) ?_ ?_) ?_ ?_) ?_, rfl⟩
    <;> decide

end Churn

def main (args : List String) : IO Unit := do
  let some counts := args.mapM String.toNat? | throw (IO.userError "expected natural numbers")
  if counts.isEmpty then throw (IO.userError "expected A D R F single late")
  Churn.check counts
