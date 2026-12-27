import Std

namespace Idle

/- One worker, initially clean. A clean worker waits indefinitely, a dirty
worker uses a 500 ms timeout. Inputs describe outcomes, not elapsed time.
An impossible timeout on an indefinite wait is harmless in this model.
Only the timeout branch's bookkeeping is logged. The action order is an
assumption about the implementation, not a proof of atomicity, scheduler
fairness, memory returned to the OS, or eventual timeout. -/

inductive Mode where | clean | dirty | stopped
inductive Event where | guest | timeout | interrupted | stale | stop
  deriving DecidableEq
inductive Action where | leaveAvailable | releaseKept
  deriving DecidableEq

def step : Mode → Event → Mode × List Action
  | .stopped, _ => (.stopped, [])
  | _, .stop => (.stopped, [])
  | _, .guest => (.dirty, [])
  | .dirty, .timeout => (.clean, [.leaveAvailable, .releaseKept])
  | s, _ => (s, [])

def run (s : Mode) : List Event → Mode × List Action
  | [] => (s, [])
  | e :: es =>
    let (next, now) := step s e
    let (last, later) := run next es
    (last, now ++ later)

def pending : Mode → Nat
  | .dirty => 1
  | _ => 0

-- Every suffix, including one starting just after a release, has this bound.
theorem budget (s : Mode) (es : List Event) :
    (run s es).2.count .releaseKept + pending (run s es).1 ≤
      pending s + es.count .guest := by
  induction es generalizing s with
  | nil => simp [run]
  | cons e es ih =>
    have tail := ih (step s e).1
    cases s <;> cases e <;> simp [run, step, pending, List.count_cons] at tail ⊢ <;> omega

theorem atMostOnePerGuest (es : List Event) :
    (run .clean es).2.count .releaseKept ≤ es.count .guest := by
  have h := budget .clean es
  simp [pending] at h
  omega

theorem stopped (es : List Event) : run .stopped es = (.stopped, []) := by
  induction es with
  | nil => rfl
  | cons e es ih => simp [run, step, ih]

theorem noRepeat (es : List Event) (h : Event.guest ∉ es) :
    (run .dirty (.timeout :: es)).2 = [.leaveAvailable, .releaseKept] := by
  suffices (run .clean es).2 = [] by simp [run, step, this]
  induction es with
  | nil => rfl
  | cons e es ih =>
    cases e <;> simp [run, step, stopped] at h ⊢ <;> exact ih h

theorem staysPending (es : List Event) (ht : Event.timeout ∉ es) (hs : Event.stop ∉ es) :
    run .dirty es = (.dirty, []) := by
  induction es with
  | nil => rfl
  | cons e es ih =>
    cases e <;> simp [run, step] at ht hs ⊢ <;> simp [ih ht hs]

end Idle
