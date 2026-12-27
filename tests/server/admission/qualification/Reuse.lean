import Std

namespace Reuse

-- Successful exchanges only. A recorded replacement follows the current
-- reply. It may be the final event, leaving a new socket unused.
abbrev Change := Option Nat

def assign (port : Nat) : List Change → List Nat
  | [] => []
  | change :: more => port :: assign (change.getD port) more

-- Independent prefix rule. Read the changes before request i backwards.
-- Use the most recent replacement, or the original port if there is none.
def owner (initial : Nat) (past : List Change) : Nat :=
  (past.reverse.findSome? id).getD initial

theorem extend (initial : Nat) (change : Change) (past : List Change) :
    owner initial (change :: past) = owner (change.getD initial) past := by
  unfold owner
  rw [List.reverse_cons, List.findSome?_append]
  cases past.reverse.findSome? id <;> cases change <;> rfl

theorem assigned_once (port : Nat) (events : List Change) :
    (assign port events).length = events.length := by
  induction events generalizing port with
  | nil => rfl
  | cons e es ih => simp [assign, ih]

theorem assignment (initial : Nat) (events : List Change) (i : Nat) (h : i < events.length) :
    (assign initial events)[i]? = some (owner initial (events.take i)) := by
  induction events generalizing i initial with
  | nil => simp at h
  | cons e es ih =>
    cases i with
    | zero => rfl
    | succ n =>
      rw [List.take_succ_cons, extend]
      exact ih (e.getD initial) n (Nat.lt_of_succ_lt_succ h)

-- A count alone cannot detect assigning a closing exchange to its successor.
example : (assign 1 [none, some 2, none])[1]? = some 1 ∧
    (assign 1 [none, some 2, none])[2]? = some 2 := by decide

end Reuse
