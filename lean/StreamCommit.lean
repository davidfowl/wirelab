import StreamLength

namespace StreamCommit
open StreamLength

-- Each completed write has a size. Failure includes a transport fault,
-- cancellation or an aborted producer. A caller may continue after an error.
inductive Event where
  | write (size : Nat)
  | failure

inductive State where
  | active (left : Option Nat)
  | failed

def advance (step : Debit) : State → Event → State
  | .failed, _ | _, .failure => .failed
  | .active none, .write _ => .active none
  | .active (some left), .write n =>
    match step left n with
    | some rest => .active (some rest)
    | none => .failed

def complete : State → Prop
  | .failed => False
  | .active left => left = none ∨ left = some 0

-- Independent of the write loop. Any failure invalidates the total.
def total : List Event → Option Nat
  | [] => some 0
  | .failure :: _ => none
  | .write n :: xs => (total xs).map (n + ·)

theorem sticky (step : Debit) (xs : List Event) :
    xs.foldl (advance step) .failed = .failed := by
  induction xs with
  | nil => rfl
  | cons e xs ih => cases e <;> exact ih

-- A known length stays binding even when trailers force chunked output.
-- Completion authorizes the terminal chunk when needed. Connection reuse
-- separately requires successful output and a persistent exchange.
theorem exact {step : Debit} (ok : Refines step) (length : Option Nat) (xs : List Event) :
    complete (xs.foldl (advance step) (.active length)) ↔
    ∃ size, total xs = some size ∧ (length = none ∨ length = some size) := by
  induction xs generalizing length with
  | nil => simp [complete, total]
  | cons e xs ih =>
    cases e with
    | failure => simp [advance, sticky, complete, total]
    | write n =>
      cases length with
      | none =>
        simp only [List.foldl_cons, advance, ih, total]
        cases total xs <;> simp
      | some left =>
        by_cases h : n ≤ left <;> simp [advance, ok left n, h, ih, total, sticky]
        all_goals cases total xs <;> simp [complete] <;> omega

theorem overrun {step : Debit} (ok : Refines step) (left n : Nat)
    (large : left < n) (rest : List Event) :
    (.write n :: rest).foldl (advance step) (.active (some left)) = .failed := by
  simp [advance, ok left n, Nat.not_le.mpr large, sticky]

#print axioms sticky
#print axioms exact
#print axioms overrun
end StreamCommit
