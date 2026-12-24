import Outstanding

namespace ClientReuse
open Outstanding

-- For a buffered connection with one outstanding request, any number of
-- interim events can precede its one complete, self-delimited final reply.
def Allowed : List Event → Prop
  | [] => False
  | .info :: rest => Allowed rest
  | .final :: rest => rest = []
  | _ => False

-- Independent observation of the general queue machine. Emptying the
-- queue alone does not entitle the caller to send another request.
def CanSend {α : Type} (method : α) (events : List Event) : Prop :=
  (run [method] events).unanswered = [] ∧ (run [method] events).stopped = false

theorem exactly {α : Type} (method : α) (events : List Event) :
    CanSend method events ↔ Allowed events := by
  induction events with
  | nil => simp [CanSend, run, Allowed]
  | cons event rest ih =>
    cases event with
    | info => exact ih
    | final => cases rest <;> simp [CanSend, run, Allowed]
    | peerClose | fault => simp [CanSend, run, Allowed]

theorem suffix {α : Type} (method : α) (events : List Event) (extra : Event)
    (ready : CanSend method events) : ¬CanSend method (events ++ [extra]) := by
  unfold CanSend at *
  rw [Outstanding.split]
  simp [resume, ready.1, ready.2, run]

-- Weakening reuse to just "nothing outstanding" incorrectly authorizes
-- another send after a complete closing response.
example : (run ["GET"] [.peerClose]).unanswered = [] ∧
    ¬CanSend "GET" [.peerClose] := by simp [CanSend, run]

#print axioms exactly
#print axioms suffix
end ClientReuse
