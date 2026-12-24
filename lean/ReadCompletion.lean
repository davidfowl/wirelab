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

-- The operands are signed Int64 tick counts interpreted as integers.
-- ldarg.0, ldarg.1, clt, ret. Also recognize the inclusive mutant,
-- which negates cgt. The clock source and argument selection are assumed.
def timely (elapsed limit : Int) : List Nat → Option Bool
  | [2, 3, 0xfe, 4, 0x2a] => some (decide (elapsed < limit))
  | [2, 3, 0xfe, 2, 0x16, 0xfe, 1, 0x2a] => some (!decide (elapsed > limit))
  | _ => none

theorem deadline (elapsed limit : Int) :
    timely elapsed limit comparison = some (decide (elapsed < limit)) := by rfl

-- The public reader shares the smaller budget. An entire final gap
-- counts even when the last read returns normally without a timer signal.
theorem completion (prior : List Nat) (last body handler : Nat) (cancelled : Bool) :
    (permits cancelled pull = some true ∧
      timely (prior.sum + last : Nat) (min body handler : Nat) comparison = some true) ↔
    cancelled = false ∧ prior.sum + last < body ∧ prior.sum + last < handler := by
  rw [pullGuard, deadline]
  simp
  omega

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
#print axioms deadline
#print axioms completion
#print axioms exactPrefix
end ReadCompletion
