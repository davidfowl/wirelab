import Std

/-!
# Buffered dispatch after a queued turn (#295)

A valid buffered request has finished reading. Model the earlier head admission
and the two gates after the turn. Event numbers order observations, not clock
ticks. A cancellation time is when the linked token sees it (equality counts),
or a number past the trace if absent. Host abort means direct cancellation.
For graceful shutdown only the grace deadline cancels an admitted exchange.

Elapsed ticks are sampled separately at CheckBodyClock, from bodyStart through
the queued wait. The budget includes credit already earned while reading.
Positive Content-Length and all chunked requests use this check, even a
zero-data chunked request. Absent or zero Content-Length has only the timer
callback. A delayed callback can therefore allow an empty request through.
This is a permission model. It assumes the checks run and says nothing about
worker progress, runtime timer delivery or atomic entry into the C# handler.
-/
namespace QueuedDispatch

structure Events where
  admission : Nat
  drain : Nat
  tokenCheck : Nat
  abort : Nat
  graceExpired : Nat
  timerFired : Nat

inductive BodyClock
  | unarmed
  | timed (elapsed base earned : Nat)

def allows (e : Events) (clock : BodyClock) : Bool :=
  if e.drain ≤ e.admission then false
  else if e.abort ≤ e.tokenCheck ∨ e.graceExpired ≤ e.tokenCheck ∨
          e.timerFired ≤ e.tokenCheck then false
  else match clock with
    | .unarmed => true
    | .timed elapsed base earned => decide (elapsed < base + earned)

def inBudget : BodyClock → Prop
  | .unarmed => True
  | .timed elapsed base earned => elapsed < base + earned

-- A drain between admission and the token check is harmless on its own.
theorem permission (e : Events) (clock : BodyClock) :
    allows e clock = true ↔
      e.admission < e.drain ∧
      e.tokenCheck < min e.abort (min e.graceExpired e.timerFired) ∧
      inBudget clock := by
  cases clock <;> simp [allows, inBudget] <;> omega

-- No assumption on the body timer callback, including when it is late.
theorem expired (e : Events) (elapsed base earned : Nat) (h : base + earned ≤ elapsed) :
    allows e (.timed elapsed base earned) = false := by
  simp [← Bool.not_eq_true, permission, inBudget, Nat.not_lt.mpr h]

-- A host abort can still occur between the token sample and app entry.
example : ∃ (e : Events) (entry : Nat),
    e.admission < e.drain ∧ e.drain < e.tokenCheck ∧
    allows e .unarmed = true ∧ e.tokenCheck < e.abort ∧ e.abort < entry := by
  exact ⟨⟨1, 2, 3, 4, 6, 6⟩, 5, by decide⟩

end QueuedDispatch
