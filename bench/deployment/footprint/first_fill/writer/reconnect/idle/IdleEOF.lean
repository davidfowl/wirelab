import Std

/- #296. Model of the waits immediately before RequestLine in Wire.Session.
   Assume the same unread suffix, completed refill (including retirement
   rescue), cleanup and cancellation observations. A zero-byte readiness
   probe is NOT a completed refill. The model does not check IL, async
   scheduling, slot ownership or the parser downstream of this decision. -/
namespace IdleEOF

abbrev Bytes := List UInt8
inductive Failure where
  | eof | io | ownCancellation | otherCancellation
  deriving DecidableEq
inductive Outcome where
  | rejected | transportFailed | cancelled | headerTimeout | applicationFailed | completed
  deriving DecidableEq

structure Observation where
  reply : Bytes
  metric : Option Outcome
  propagated : Option Failure
  deriving DecidableEq

-- A buffered suffix wins even over a pending cancellation. Otherwise the
-- transport can return bytes (including none) or throw, including EOF.
def input (suffix : Bytes) (refill : Except Failure Bytes) : Except Failure Bytes :=
  if suffix.isEmpty then refill else .ok suffix

inductive Build where
  | stock | guarded | broad
inductive Exit where
  | arrived (bytes : Bytes)
  | returned
  | raised (cause : Failure)

-- Only the first wait opts in. The broad mutant also returns after a
-- skipped CRLF, ignoring both the call site and the active exchange.
def fill (build : Build) (first active : Bool) : Except Failure Bytes → Exit
  | .error cause => .raised cause
  | .ok [] =>
    match build with
    | .stock => .raised .eof
    | .guarded => if first && !active then .returned else .raised .eof
    | .broad => .returned
  | .ok (b :: bs) => .arrived (b :: bs)

-- ServerMetrics.StoppedOutcome during the head phase. Stop includes
-- host abort or drain. Cancellation by another token has lower priority.
def stopped (stop expired : Bool) (cause : Failure) : Outcome :=
  if stop then .cancelled
  else if expired || cause == .ownCancellation then .headerTimeout
  else if cause == .otherCancellation then .applicationFailed
  else .transportFailed

-- RunSessionAsync swallows EOF, rethrows ordinary I/O and cancellation,
-- and attempts Rejected on normal return. Settle counts only active work.
def observe (active stop expired : Bool) (next : Bool → Bytes → Observation) :
    Exit → Observation
  | .arrived bs => next true bs
  | .returned => ⟨[], if active then some .rejected else none, none⟩
  | .raised cause =>
    ⟨[], if active then some (stopped stop expired cause) else none,
     if cause == .eof then none else some cause⟩

-- Any parser continuation sees the same bytes and active flag. No
-- relationship between the stop flag, deadline and refill is required.
theorem equivalent (first active stop expired : Bool) (suffix : Bytes)
    (refill : Except Failure Bytes) (next : Bool → Bytes → Observation) :
    observe active stop expired next (fill .guarded first active (input suffix refill)) =
    observe active stop expired next (fill .stock first active (input suffix refill)) := by
  cases input suffix refill with
  | error => rfl
  | ok bytes =>
    cases bytes with
    | cons => rfl
    | nil => cases active <;> cases first <;> rfl

-- The first read delivered CRLF. The parser skips it with active = true.
-- Both executions stay silent, but the counter changes in the mutant.
def blankRetry (build : Build) : Observation :=
  observe false false false (fun active _ =>
    observe active false false (fun _ bs => ⟨bs, some .completed, none⟩)
      (fill build false active (input [] (.ok []))))
    (fill build true false (input [] (.ok [13, 10])))

example : blankRetry .stock = ⟨[], some .transportFailed, none⟩ ∧
    blankRetry .broad = ⟨[], some .rejected, none⟩ := by decide

end IdleEOF
