import Std

/- One worker. A real guest replaces any prior allowance. Interrupted waits
and stale events do nothing. A successful attempt includes return of the
allocator call in this event model. Stop truncates the trace. -/
namespace Pass

inductive Phase where | clean | first | follow
inductive Event where | visit | claim | denied | stale
  deriving DecidableEq

def step (again : Bool) : Phase → Event → Phase × Nat
  | _, .visit => (.first, 0)
  | .first, .claim => (if again then .follow else .clean, 1)
  | .follow, .claim => (.clean, 1)
  | _, .denied => (.clean, 0)
  | s, _ => (s, 0)

def credit (again : Bool) : Phase → Nat
  | .first => if again then 2 else 1
  | .follow => 1
  | .clean => 0

def calls (again : Bool) (s : Phase) : List Event → Nat
  | [] => 0
  | e :: es => (step again s e).2 + calls again (step again s e).1 es

theorem bounded (again : Bool) (s : Phase) (es : List Event) :
    calls again s es ≤ credit again s + credit again .first * es.count .visit := by
  induction es generalizing s with
  | nil => simp [calls]
  | cons e es ih =>
    have tail := ih (step again s e).1
    cases again <;> cases s <;> cases e <;>
      simp [calls, step, credit, List.count_cons] at tail ⊢ <;> omega

-- The previous one-call budget must fail on this candidate.
example : calls true .clean [.visit, .claim, .claim] = 2 ∧
          calls false .clean [.visit, .claim, .claim] = 1 := by decide

-- A real guest displaces the pending second pass. A denial disarms it.
example : calls true .clean [.visit, .claim, .visit, .claim, .claim, .claim] = 3 ∧
          calls true .clean [.visit, .claim, .denied, .claim] = 1 := by decide

/- For the snapshot, assume one writer per row, no wrap, consequence
before cause loads, and that each attempt consumes a distinct allowance.
d,b,t count second completions, claims and denials. r,a,s count first.
These are cumulative bounds, not a simultaneous cut or a timing proof. -/
def valid (g a r s b d t : Nat) : Prop :=
  r ≤ a ∧ a + s ≤ g ∧ d ≤ b ∧ b + t ≤ r

instance (g a r s b d t : Nat) : Decidable (valid g a r s b d t) := by
  unfold valid
  infer_instance

-- At the loads of a, r, b assume the writer obeys valid. The only other
-- facts needed are monotonicity from the earlier loads of s,t,d to those
-- cuts, and monotonicity of g,a,r between their load and the relevant cut.
-- Reading the other way round could see an old g=0 and new a=1.
theorem snapshot
    (atA : valid ga a ra sa ba da ta)
    (atR : valid gr ar r sr br dr tr)
    (atB : valid gb ab rb sb b db tb)
    (ord : ga ≤ g ∧ s ≤ sa ∧ ar ≤ a ∧ rb ≤ r ∧ d ≤ db ∧ t ≤ tb) :
    valid g a r s b d t := by
  unfold valid at *
  omega

theorem observed (ok : valid g a r s b d t) :
    r + d ≤ 2 * g ∧ (b = 0 → r + d ≤ g) := by
  unfold valid at ok
  omega

end Pass

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [g,a,r,s,b,d,t] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected seven counters")
    unless decide (Pass.valid g a r s b d t) do
      throw (IO.userError "claim or return without credit")
    IO.println s!"{r+d} {2*g} {r+d-g}"
