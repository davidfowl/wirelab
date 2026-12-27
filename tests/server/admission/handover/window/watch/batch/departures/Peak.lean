import Std

namespace Admission

-- The room starts full. S is the client starting a connection. D is
-- the actual release of a departing original slot. R retires one
-- original for pressure. A is completed registration of a new peer.
-- No failures, retries, duplicate events or departing newcomers.
structure State where
  started : Nat := 0
  departed : Nat := 0
  retired : Nat := 0
  admitted : Nat := 0
  peak : Nat := 0

def step (x : State) : Char → Option State
  | 'S' => some { x with started := x.started + 1 }
  | 'D' => some { x with departed := x.departed + 1 }
  | 'R' => if x.admitted = x.departed + x.retired ∧ x.admitted < x.started then
             some { x with retired := x.retired + 1 }
           else none
  | 'A' => if x.admitted < x.departed + x.retired ∧ x.admitted < x.started then
             some { x with admitted := x.admitted + 1, peak := max x.peak (x.admitted + 1 - x.departed) }
           else none
  | _ => none

-- Peak is the largest excess of admissions over departures at an
-- admission step. No other event can increase that excess.
def Bound (x : State) : Prop :=
  x.admitted ≤ x.departed + x.peak ∧ x.peak ≤ x.retired ∧
  x.retired ≤ x.peak + 1 ∧ x.retired ≤ x.started ∧ x.admitted ≤ x.started

theorem oneStep (hx : Bound x) (h : step x c = some y) : Bound y := by
  unfold Bound at *
  unfold step at h
  split at h <;> try split at h
  all_goals cases h <;> simp only <;> omega

def run (x : State) : List Char → Option State
  | [] => some x
  | c :: cs => (step x c).bind fun y => run y cs

theorem bounded (hx : Bound x) (h : run x cs = some y) : Bound y := by
  induction cs generalizing x with
  | nil => cases h; exact hx
  | cons c cs ih =>
    simp only [run] at h
    cases hs : step x c with
    | none => simp [hs] at h
    | some z => exact ih (oneStep hx hs) (by simpa [hs] using h)

-- For every successful prefix, the number retired is at most one
-- above this lower bound and never exceeds started demand.
theorem oneSpare (h : run {} events = some y) :
    y.retired ≤ y.peak + 1 ∧ y.retired ≤ y.started := by
  have := bounded (by simp [Bound] : Bound {}) h
  unfold Bound at this
  omega

-- A voluntary departure can race a justified retirement. The one
-- extra slot is attainable, even after the waiter has been served.
example : (run {} "SRDA".toList).map (fun x => (x.retired, x.peak)) = some (1, 0) := by decide
example : (run {} "SDRA".toList).isNone := by decide

def replay (word : String) : IO Unit := do
  let some y := run {} word.toList | throw (IO.userError s!"invalid admission order: {word}")
  unless y.admitted = y.started do throw (IO.userError "missing admission")
  IO.println s!"{y.retired} {y.peak}"

end Admission

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "expected admission traces")
  args.forM Admission.replay
