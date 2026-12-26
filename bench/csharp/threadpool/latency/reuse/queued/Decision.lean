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
    e.admission < e.tokenCheck ∧ entry < e.drain ∧
    allows e (.timed 0 80000000 10000000) = true ∧ e.tokenCheck < e.abort ∧ e.abort < entry := by
  exact ⟨⟨1, 6, 3, 4, 6, 6⟩, 5, by decide⟩

end QueuedDispatch

open QueuedDispatch

-- Bind the permission theorem to observed callback counts. Event 1 admits
-- the request, 2 starts drain if requested, 3 is the worker's token sample
-- and 4 is the late-abort hook. No timer callback runs in an elapsed case.
def observation (action : String) (length ticks : Nat) : Option Bool := do
  let openHost : Events := ⟨1, 6, 3, 6, 6, 6⟩
  let events ← match action with
    | "abort" => some {openHost with abort := 2}
    | "drain" => some {openHost with drain := 2}
    | "expire" => some {openHost with drain := 2, graceExpired := 3}
    | "late" => some {openHost with abort := 4}
    | "elapsed" => some openHost
    | _ => none
  let clock := if length = 0 then BodyClock.unarmed
    else BodyClock.timed ticks 80000000 (length / 65536 * 10000000)
  return allows events clock

-- The Python replay checks the full schedule, controls, credit, wire and
-- outcome. Feed only rows with both guards to the unmodified Lean rule.
def main (args : List String) : IO Unit := do
  let [path] := args | throw (IO.userError "expected queue.csv")
  let mut count := 0
  for row in (← IO.FS.lines path) do
    if !row.startsWith "guarded," then continue
    let [_, action, size, ticks, _, _, _, calls, _, _, _, _] := row.splitOn ","
      | throw (IO.userError "bad row")
    let some allowed := do observation action (← size.toNat?) (← ticks.toNat?)
      | throw (IO.userError "invalid schedule")
    if calls != (if allowed then "1" else "0") then
      throw (IO.userError s!"handler entry disagrees with model for {action}, {size} bytes at {ticks} ticks")
    count := count + 1
  if count != 10 then throw (IO.userError "expected ten guarded observations")
  IO.println "Lean matched all ten guarded callback counts."
