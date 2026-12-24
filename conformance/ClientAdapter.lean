import ClientReuse

namespace ClientCandidate
open Outstanding

-- Replace State, begin, step and ready with your client model. A trace starts
-- after accepting one request and ends before accepting another.
inductive State where
  | awaiting | reusable | retired
  deriving DecidableEq

def begin := State.awaiting

def step : State → Event → State
  | .awaiting, .info => .awaiting
  | .awaiting, .final => .reusable
  | _, _ => .retired

def ready (s : State) := s == .reusable

-- Keep the smallest counterexample visible if the general proof breaks.
example : ready ([Event.peerClose].foldl step begin) = false := by decide

private theorem retired (es : List Event) :
    es.foldl step .retired = .retired := by
  induction es <;> simp [step, *]

theorem refines (es : List Event) :
    ready (es.foldl step begin) = true ↔ ClientReuse.Allowed es := by
  unfold begin
  induction es with
  | nil => simp [ClientReuse.Allowed, ready] <;> decide
  | cons e es ih =>
    cases e with
    | info => exact ih
    | final => cases es <;> simp [step, retired, ready, ClientReuse.Allowed] <;> decide
    | peerClose | fault => simp [step, retired, ready, ClientReuse.Allowed] <;> decide
end ClientCandidate
