import CompletionBytes

namespace ReadCompletion
open CompletionBytes

-- The inspector follows the successful await continuation to this slice.
-- Argument 0 is the Wire receiver. Interpret only ldarg.0, ldflda and call.
-- We assume the BCL call throws exactly when its token is cancelled.
-- An empty slice falls through. An unknown instruction has no semantics.
def permits (cancelled : Bool) : List Nat → Option Bool
  | [] => some true
  | [0x02, 0x7c, a,b,c,d, 0x28, e,f,g,h] =>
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

-- The extractor resolves the field loads and validates both targets.
-- Keep the constant, branch instructions and displacements from the CIL.
-- Mode.Fixed is 1. blt.s skips the pre-wait check only for unread input.
-- ble.s is the altered build that also skips it on an empty buffer.
def preWait (mode pos stop : Int) : List Nat → Option Bool
  | [0x17, 0x33, 14, 0x32, 6] => some (decide (mode ≠ 1 ∨ pos ≥ stop))
  | [0x17, 0x33, 14, 0x31, 6] => some (decide (mode ≠ 1 ∨ pos > stop))
  | _ => none

theorem skipOnlyBuffered (mode pos stop : Int) :
    preWait mode pos stop branches = some false ↔ mode = 1 ∧ pos < stop := by
  simp [preWait, branches]

-- Normal continuation right after the token guard. Match the same
-- CheckBodyClock method as at entry, before testing the byte count.
def checksTime : List Nat → Bool
  | [0x02, 0x28, a,b,c,d] => decide ([a,b,c,d] = clockMethod)
  | _ => false

theorem publication : checksTime postClock = true := by rfl

-- Compare the old two-sample decision and the one-sample decision at
-- the same publication instant. This requires a monotone clock and
-- unchanged limit. We do not infer elapsed time from a handler's work.
theorem bufferedDecision (first last limit : Int) (mono : first ≤ last) :
    (timely first limit comparison = some true ∧ timely last limit comparison = some true) ↔
    (checksTime postClock = true ∧ timely last limit comparison = some true) := by
  rw [deadline, deadline, publication]
  simp
  omega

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
#print axioms skipOnlyBuffered
#print axioms publication
#print axioms bufferedDecision
end ReadCompletion
