import Std
namespace Outstanding

-- Events describe one connection. Final means the entire framed response
-- has completed. PeerClose includes a complete close-delimited response.
inductive Event where
  | info | final | peerClose | fault
  deriving DecidableEq, Repr

-- Independent count specification. Cut the trace at the first terminal
-- event, counting a completed closing reply but never counting a fault.
def finals : List Event → Nat
  | [] => 0
  | .info :: es => finals es
  | .final :: es => 1 + finals es
  | .peerClose :: _ => 1
  | .fault :: _ => 0

structure Outcome (α : Type) where
  delivered : List α
  unanswered : List α
  stopped : Bool
  deriving Repr, DecidableEq

-- A response advances the queue only on completion. Unsolicited data
-- on an idle connection prevents reuse. No fresh request enters this run.
def run {α : Type} (queue : List α) : List Event → Outcome α
  | [] => ⟨[],queue,false⟩
  | e :: es =>
    match queue with
    | [] => ⟨[],[],true⟩
    | x :: xs =>
      match e with
      | .info => run queue es
      | .fault => ⟨[],queue,true⟩
      | .peerClose => ⟨[x],xs,true⟩
      | .final =>
        let later := run xs es
        ⟨x :: later.delivered,later.unanswered,later.stopped⟩

theorem ordered {α : Type} (queue : List α) (es : List Event) :
    (run queue es).delivered = queue.take (finals es) ∧
    (run queue es).unanswered = queue.drop (finals es) := by
  induction es generalizing queue with
  | nil => simp [run,finals]
  | cons e es ih =>
    cases queue with
    | nil => simp [run]
    | cons x xs =>
      cases e with
      | info => exact ih (x :: xs)
      | final =>
        have h := ih xs
        simp [run,finals,Nat.add_comm 1,h.1,h.2]
      | peerClose => simp [run,finals]
      | fault => simp [run,finals]

theorem recover {α : Type} (queue : List α) (es : List Event) :
    (run queue es).delivered ++ (run queue es).unanswered = queue := by
  rw [(ordered queue es).1,(ordered queue es).2,List.take_append_drop]

def resume {α : Type} (first : Outcome α) (es : List Event) : Outcome α :=
  if first.stopped then first else
    let second := run first.unanswered es
    ⟨first.delivered ++ second.delivered,second.unanswered,second.stopped⟩

theorem split {α : Type} (queue : List α) (a b : List Event) :
    run queue (a ++ b) = resume (run queue a) b := by
  induction a generalizing queue with
  | nil => simp [run,resume]
  | cons e es ih =>
    cases queue with
    | nil => simp [run,resume]
    | cons x xs =>
      cases e with
      | info => exact ih (x :: xs)
      | final =>
        simp only [List.cons_append,run,ih xs]
        cases eq : run xs es with
        | mk delivered rest stop => cases stop <;> simp [resume]
      | peerClose => rfl
      | fault => rfl

theorem stopped {α : Type} (queue : List α) (a b : List Event)
    (h : (run queue a).stopped = true) :
    run queue (a ++ b) = run queue a := by
  rw [split]; simp [resume,h]

end Outstanding
#print axioms Outstanding.ordered
#print axioms Outstanding.recover
#print axioms Outstanding.split
#print axioms Outstanding.stopped
