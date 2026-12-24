import CompletionBytes

namespace ReadCompletion
open CompletionBytes

-- The inspector follows the successful await continuation to this slice.
-- Local 1 is the Wire receiver. Interpret only ldloc.1, ldflda and call.
-- We assume the BCL call throws exactly when its token is cancelled.
-- An empty slice falls through. An unknown instruction has no semantics.
def permits (cancelled : Bool) : List Nat → Option Bool
  | [] => some true
  | [0x07, 0x7c, a,b,c,d, 0x28, e,f,g,h] =>
    if [a,b,c,d] = tokenField ∧ [e,f,g,h] = throwMethod then some (!cancelled)
    else none
  | _ => none

theorem bufferedGuard (cancelled : Bool) :
    permits cancelled buffered = some (!cancelled) := by cases cancelled <;> rfl

theorem pullGuard (cancelled : Bool) :
    permits cancelled pull = some (!cancelled) := by cases cancelled <;> rfl

-- One connection under a single non-resettable cancellation signal.
-- A completion here denotes the sample after the await, before publication.
-- Its payload is opaque, so the same rule applies to bytes and trailers.
inductive Event where
  | cancel
  | complete (isPull : Bool) (payload : Nat)

-- Independent policy. Keep exactly the prefix preceding the first cancel.
def allowed : List Event → List Nat
  | [] | .cancel :: _ => []
  | .complete _ n :: rest => n :: allowed rest

-- Cancellation is sticky even if a transport subsequently returns normally.
def run (cancelled : Bool) : List Event → Option (List Nat)
  | [] => some []
  | .cancel :: rest => run true rest
  | .complete isPull n :: rest =>
    match permits cancelled (if isPull then pull else buffered) with
    | some true => (run cancelled rest).map (n :: ·)
    | some false => some []
    | none => none

theorem stopped (xs : List Event) : run true xs = some [] := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    cases x with
    | cancel => exact ih
    | complete p n => cases p <;> simp [run, bufferedGuard, pullGuard]

theorem exactPrefix (xs : List Event) : run false xs = some (allowed xs) := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    cases x with
    | cancel => exact stopped xs
    | complete p n => cases p <;> simp [run, allowed, bufferedGuard, pullGuard, ih]

-- Checking only that live reads succeed lets the empty implementation pass.
example : permits false [] = some true ∧ permits true [] = some true := by decide

#print axioms bufferedGuard
#print axioms pullGuard
#print axioms exactPrefix
end ReadCompletion
