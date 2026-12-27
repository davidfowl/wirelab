import Std

namespace ProducerResume

-- The handler and producer each enter on a pool worker. A completed
-- write may have stayed synchronous or resumed on either execution site.
inductive Site where
  | pool
  | eventLoop
  deriving DecidableEq

inductive Write where
  | synchronous
  | resumed (site : Site)

def afterWrite (caller : Site) : Write → Site
  | .synchronous => caller
  | .resumed site => site

-- Assume the check distinguishes the event loop from a pool worker,
-- and a completed handoff runs on a worker before any producer code.
def returnToPool (checked : Bool) (site : Site) : Site :=
  if checked && site == .eventLoop then .pool else site

-- Record only the site where user code continues after each write.
-- A guard itself can execute on the loop. Model finite completed
-- prefixes, without assuming a write or handoff eventually completes.
def trace (checked : Bool) (caller : Site) : List Write → List Site
  | [] => []
  | w :: rest =>
    let next := returnToPool checked (afterWrite caller w)
    next :: trace checked next rest

-- Entry alone allows a suspended write to move the producer onto the
-- loop. The next synchronous write leaves it there.
theorem entryTrace : trace false .pool [.resumed .eventLoop, .synchronous] =
    [.eventLoop, .eventLoop] := by decide

theorem entryInsufficient :
    ¬ ∀ writes, trace false .pool writes = List.replicate writes.length Site.pool := by
  intro all
  have bad := all [.resumed .eventLoop, .synchronous]
  rw [entryTrace] at bad
  contradiction

theorem guarded (writes : List Write) :
    trace true .pool writes = List.replicate writes.length Site.pool := by
  have guard (s : Site) : returnToPool true s = .pool := by cases s <;> rfl
  induction writes with
  | nil => rfl
  | cons w rest ih => simp [trace, guard, ih, List.replicate_succ]

end ProducerResume
