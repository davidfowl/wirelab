import Std

namespace ProducerExits

-- The producer starts on a worker and issues sequential writes. Only a
-- suspended write can change its site before the return check.
inductive Site where
  | worker | socketLoop
  deriving DecidableEq

inductive Completion where
  | synchronous
  | resumed (site : Site)

inductive Outcome where
  | success | applicationCancelled | writeFailed
  deriving DecidableEq

def finish (caller : Site) : Completion → Site
  | .synchronous => caller
  | .resumed site => site

-- Assume accurate site detection and a completed handoff to a worker
-- before any producer code, including the catch or finally block.
def deliver (checked : Bool) (site : Site) : Site :=
  if checked && site == .socketLoop then .worker else site

abbrev Policy := Outcome → Bool
def every : Policy := fun _ => true
def successOnly : Policy := fun outcome => outcome == .success

-- Record each return to user code. An exceptional exit is terminal.
-- Inputs after it are ignored even if more writes were planned.
def trace (guard : Policy) (caller : Site) : List (Outcome × Completion) → List (Outcome × Site)
  | [] => []
  | (outcome, completion) :: rest =>
    let next := deliver (guard outcome) (finish caller completion)
    (outcome, next) :: (if outcome == .success then trace guard next rest else [])

def successes (writes : List Completion) := writes.map fun w => (Outcome.success, w)

-- A finite prefix of successful writes, then the first exceptional exit.
-- No assumption of eventual completion or fairness. This models scheduling,
-- not the C# runtime, a custom scheduler, or other awaits in the producer.
theorem guarded (writes : List Completion) (last : Outcome) (terminal : last ≠ .success)
    (completion : Completion) (later : List (Outcome × Completion)) :
    trace every .worker (successes writes ++ (last, completion) :: later) =
      List.replicate writes.length (.success, .worker) ++ [(last, .worker)] := by
  have safe (s : Site) : deliver true s = .worker := by cases s <;> rfl
  induction writes with
  | nil => simp [successes, trace, every, safe, terminal]
  | cons w rest ih =>
    simp only [successes, List.map_cons, List.cons_append, trace, every, safe] at *
    simp [ih, List.replicate_succ]

-- Both exceptions can expose a socket loop to user code even after a
-- successful return check. A later planned write cannot repair that exit.
theorem missed (last : Outcome) (terminal : last ≠ .success) :
    trace successOnly .worker [(.success, .resumed .socketLoop), (last, .resumed .socketLoop)] =
      [(.success, .worker), (last, .socketLoop)] := by
  cases last <;> first | contradiction | rfl

end ProducerExits
