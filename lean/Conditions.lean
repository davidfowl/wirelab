import Std
namespace Conditions

structure Tag where
  weak : Bool
  payload : List Nat
  deriving DecidableEq

inductive Selected where
  | missing | untagged | tagged (value : Tag)

inductive Field where
  | absent | star | tags (members : List Tag)

def equal (strong : Bool) (a b : Tag) : Bool :=
  (!strong || (!a.weak && !b.weak)) && a.payload == b.payload

def matchesField (strong : Bool) (s : Selected) : Field → Bool
  | .absent => false
  | .star => match s with | .missing => false | _ => true
  | .tags xs => match s with
    | .tagged current => xs.any (equal strong current)
    | _ => false

-- Independent membership requirement in terms of an existential witness.
def witness (strong : Bool) (s : Selected) : Field → Prop
  | .absent => False
  | .star => s ≠ .missing
  | .tags xs => ∃ current candidate, s = .tagged current ∧ candidate ∈ xs ∧
      (strong = true → current.weak = false ∧ candidate.weak = false) ∧
      current.payload = candidate.payload

theorem exact (strong : Bool) (s : Selected) (f : Field) :
    matchesField strong s f ↔ witness strong s f := by
  cases s <;> cases f <;> cases strong <;>
    simp [matchesField,witness,List.any_eq_true,equal,and_assoc]

theorem split (strong : Bool) (s : Selected) (xs ys : List Tag) :
    matchesField strong s (.tags (xs ++ ys)) =
    (matchesField strong s (.tags xs) || matchesField strong s (.tags ys)) := by
  cases s <;> simp [matchesField,List.any_append]

def failsMatch (s : Selected) : Field → Bool
  | .absent => false
  | f => !matchesField true s f

theorem passes (s : Selected) (m : Field) :
    failsMatch s m = false ↔ m = .absent ∨ witness true s m := by
  rw [← exact]
  cases m <;> simp [failsMatch]

def decision (failed excluded write : Bool) : Nat :=
  if failed then 412 else if excluded then (if write then 412 else 304) else 0

def cells := [false,true].flatMap fun f => [false,true].flatMap fun e =>
  [false,true].map fun w => decision f e w

def row (failed excluded : Bool) := (if failed then 2 else 0) + (if excluded then 1 else 0)

def contract (s : Selected) (m n : Field) (write : Bool) (status : Nat) : Prop :=
  let pass := m = .absent ∨ witness true s m
  let blocked := witness false s n
  (status = 0 ↔ pass ∧ ¬blocked) ∧
  (status = 304 ↔ pass ∧ blocked ∧ write = false) ∧
  (status = 412 ↔ ¬pass ∨ (blocked ∧ write = true))

theorem precedence (s : Selected) (m n : Field) (write : Bool) :
    contract s m n write (decision (failsMatch s m) (matchesField false s n) write) := by
  unfold contract
  rw [← passes,← exact]
  cases failsMatch s m <;> cases matchesField false s n <;> cases write <;> decide

#print axioms exact
#print axioms split
#print axioms precedence
end Conditions
