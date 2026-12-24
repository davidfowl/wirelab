import Std
namespace Methods
inductive Resource where
  | absent | readOnly | submit | switching
  deriving DecidableEq, Repr
inductive Verb where
  | retrieve | head | post | options | unsupported
  deriving DecidableEq, Repr
open Resource Verb

def row : Resource → Nat
  | absent => 0 | readOnly => 1 | submit => 2 | switching => 3

def col : Verb → Nat
  | retrieve => 0 | head => 1 | post => 2 | options => 3 | unsupported => 4

-- The public contract lists capabilities, independently of dispatch.
def advertised : Resource → List Verb
  | absent => []
  | readOnly => [retrieve,head,options]
  | submit => [post,options]
  | switching => [retrieve,options]

-- Zero delegates to a resource handler. OPTIONS completes at the router.
def decision : Resource → Verb → Nat
  | _, unsupported => 501
  | absent, _ => 404
  | _, options => 204
  | readOnly, retrieve | readOnly, head | submit, post | switching, retrieve => 0
  | _, _ => 405

def cells := [absent,readOnly,submit,switching].flatMap fun r =>
  [retrieve,head,post,options,unsupported].map (decision r)

def contract (r : Resource) (v : Verb) (n : Nat) : Prop :=
  ((n = 0 ∨ n = 204) ↔ v ∈ advertised r) ∧
  (n = 204 ↔ v = options ∧ r ≠ absent) ∧
  (n = 501 ↔ v = unsupported) ∧
  (n = 404 ↔ r = absent ∧ v ≠ unsupported) ∧
  (n = 405 ↔ r ≠ absent ∧ v ≠ unsupported ∧ v ∉ advertised r)

theorem exact (r : Resource) (v : Verb) : contract r v (decision r v) := by
  cases r <;> cases v <;> simp [contract,decision,advertised]

theorem allowComplete (r : Resource) (v : Verb) :
    (advertised r).Nodup ∧ (v ∈ advertised r ↔ decision r v < 400) := by
  cases r <;> cases v <;> simp [advertised,decision]

-- An immediate final refusal cannot leave the connection eligible for reuse.
inductive Action where
  | finishClose | invite | consume
  deriving DecidableEq

def admission (n : Nat) (expect body : Bool) :=
  if expect && body then if n ≥ 400 then Action.finishClose else Action.invite
  else Action.consume

theorem invitation (r : Resource) (v : Verb) (e b : Bool) :
    admission (decision r v) e b = .invite ↔ e ∧ b ∧ v ∈ advertised r := by
  rw [(allowComplete r v).2]
  cases e <;> cases b <;> simp [admission]
end Methods
