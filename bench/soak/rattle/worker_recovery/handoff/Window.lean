import Std

namespace Window

-- One normal retirement with a cleanup call. The native trace gives only
-- the outer readings. Use half-open windows on the same monotonic clock.
structure Span where
  retired : Nat
  call : Nat
  returned : Nat
  finished : Nat
  ordered : retired ≤ call ∧ call ≤ returned ∧ returned ≤ finished

def inside (atTime : Nat) (s : Span) :=
  decide (s.call ≤ atTime ∧ atTime < s.returned)

def observed (atTime : Nat) (s : Span) :=
  decide (s.retired ≤ atTime ∧ atTime < s.finished)

theorem upper (xs : List Span) (t : Nat) :
    xs.countP (inside t) ≤ xs.countP (observed t) := by
  induction xs with
  | nil => simp
  | cons x xs ih =>
    have h := x.ordered
    simp only [List.countP_cons, inside, observed, decide_eq_true_eq] at *
    split <;> split <;> omega

-- The same timestamps can enclose a call wholly after the probe.
theorem uncertain :
    let a : Span := ⟨1, 2, 4, 6, by decide⟩
    let b : Span := ⟨1, 4, 5, 6, by decide⟩
    observed 3 a = observed 3 b ∧ inside 3 a ≠ inside 3 b := by decide

#print axioms upper
end Window
