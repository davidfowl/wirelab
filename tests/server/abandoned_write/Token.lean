import Std

namespace Token

-- #168. A committed ordinary producer raised OperationCanceledException.
-- The server token was live at the filter. Use nonnegative TimeSpan ticks
-- from a single sample, including a deadline reached before timer delivery.
inductive Cause where
  | ApplicationFailed | ResponseTimeout | Cancelled
  deriving DecidableEq, Repr

def select (same : Bool) (elapsed limit : Nat) : Cause :=
  if same && decide (elapsed ≥ limit) then .ResponseTimeout else .ApplicationFailed

-- Check a saved outcome against the local rule, independently of select.
abbrev Observed (same : Bool) (elapsed limit : Nat) (outcome : Cause) : Prop :=
  (outcome = .ResponseTimeout ∧ same = true ∧ limit ≤ elapsed) ∨
  (outcome = .ApplicationFailed ∧ (same = false ∨ elapsed < limit))

theorem decision (same : Bool) (elapsed limit : Nat) :
    Observed same elapsed limit (select same elapsed limit) := by
  cases same <;> by_cases h : elapsed ≥ limit <;> simp [Observed, select, h] <;> omega

-- One outstanding write. Only cleanup after the join can publish. Model
-- repeated events to check idempotence as well as arbitrarily late signals.
inductive Event where
  | stop | timer | drain | dispose

structure State where
  saved : Cause
  pending : Bool := true
  released : Bool := false
  counts : List Cause := []

def step (s : State) : Event → State
  | .stop | .timer => s
  | .drain => { s with pending := false }
  | .dispose =>
    if s.pending || s.released then s
    else { s with released := true, counts := s.saved :: s.counts }

def Safe (c : Cause) (s : State) : Prop :=
  s.saved = c ∧ (s.released = true → s.pending = false) ∧
  s.counts = (if s.released then [c] else [])

private theorem preserve {c : Cause} {s : State} (h : Safe c s) (event : Event) :
    Safe c (step s event) := by
  cases event with
  | stop | timer => exact h
  | drain => exact ⟨h.1, fun _ => rfl, h.2.2⟩
  | dispose =>
    simp only [step]
    split
    · exact h
    · rename_i fresh
      simp at fresh
      simp [Safe, h.1, h.2.2, fresh.1, fresh.2]

private theorem invariant {c : Cause} {s : State} (h : Safe c s) (events : List Event) :
    Safe c (events.foldl step s) := by
  induction events generalizing s with
  | nil => exact h
  | cons e es ih => exact ih (preserve h e)

-- Any finite prefix respects the lease. After a drain and disposal the
-- one published cause satisfies the rule at the original sample. The
-- theorem does not assert that an uncooperative transport ever finishes.
theorem checked (same : Bool) (elapsed limit : Nat) (events : List Event) :
    let cause := select same elapsed limit
    let s := events.foldl step { saved := cause }
    Safe cause s ∧ (step (step s .drain) .dispose).counts = [cause] ∧
      Observed same elapsed limit cause := by
  intro cause s
  have h : Safe cause s := invariant (s := { saved := cause }) (by simp [Safe]) events
  refine ⟨h, ?_, decision _ _ _⟩
  cases done : s.released <;> simp [step, done, h.1, h.2.2]

-- Two histories with identical tokens and later signals require different
-- outcomes. No classifier using token equality alone can satisfy both.
theorem tokenAlone :
    ¬ ∃ f : Bool → Cause, ∀ elapsed, Observed true elapsed 1500000 (f true) := by
  rintro ⟨f, h⟩
  have before := h 1499999
  have equal := h 1500000
  cases e : f true <;> simp [Observed, e] at before equal

example : ¬ Observed true 1499999 1500000 .Cancelled := by decide
example : ¬ Observed true 1500000 1500000 .ApplicationFailed := by decide
example : Observed false 1500001 1500000 .ApplicationFailed := by decide

#print axioms decision
#print axioms checked
#print axioms tokenAlone
end Token
