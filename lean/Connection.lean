import Policy

namespace Session

inductive Method where
  | head | connect | other
  deriving DecidableEq

structure Reply where
  status : Nat
  transfer : Wire.Transfer
  length : Wire.Length
  complete : Bool
  closing : Bool

inductive State where
  | active (pending : List Method)
  | closed
  | detached

def mode (method : Method) (reply : Reply) :=
  Wire.decide (Wire.responseRole (method == .head) (method == .connect) reply.status)
    reply.transfer reply.length

-- A reply event is issued after consuming one framed message or on failure.
-- A failed discard, timeout or partial message is reported as incomplete.
def accept (q : State) (reply : Reply) : State :=
  match q with
  | .active [] => .closed
  | .active (m :: ms) =>
    if !reply.complete || reply.status < 100 || 599 < reply.status then .closed
    else if mode m reply == .switch then .detached
    else if !Wire.reusable (mode m reply) reply.complete reply.closing then .closed
    else if reply.status < 200 then .active (m :: ms) else .active ms
  | _ => q

def run (s : State) (xs : List Reply) := xs.foldl accept s

theorem noRecovery (xs : List Reply) :
    run .closed xs = .closed ∧ run .detached xs = .detached := by
  induction xs with
  | nil => exact ⟨rfl,rfl⟩
  | cons _ _ ih => exact ih

theorem failedDrain (pending : List Method) (r : Reply) (later : List Reply)
    (h : r.complete = false) : run (.active pending) (r :: later) = .closed := by
  change run (accept (.active pending) r) later = .closed
  cases pending <;> simp [accept,h,(noRecovery later).1]

-- Independent positive criterion for HTTP persistence and queue advancement.
def MayContinue (m : Method) (r : Reply) : Prop :=
  100 ≤ r.status ∧ r.status ≤ 599 ∧ r.complete = true ∧ r.closing = false ∧
  (mode m r = .empty ∨ mode m r = .fixed ∨ mode m r = .chunks)

theorem continuationIff (m : Method) (ms next : List Method) (r : Reply) :
    accept (.active (m :: ms)) r = .active next ↔
    MayContinue m r ∧ next = (if r.status < 200 then m :: ms else ms) := by
  unfold MayContinue accept
  cases hm : mode m r <;>
    simp [Wire.reusable, hm] <;>
    grind
end Session

#print axioms Session.failedDrain
#print axioms Session.continuationIff
