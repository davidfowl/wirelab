import Std

namespace Upgrade

-- Each nonempty item is a syntactically valid protocol, classified by
-- matching the offered name and version. Empty elements have no vote.
inductive State where
  | noneYet | onlyMatch | misses | mixed
  deriving DecidableEq, Repr
open State

def step : State → Bool → State
  | noneYet,true => onlyMatch
  | noneYet,false | misses,false => misses
  | _,_ => mixed

def index : State → Nat
  | noneYet => 0 | onlyMatch => 1 | misses => 2 | mixed => 3

def cells := [noneYet,onlyMatch,misses,mixed].flatMap fun s =>
  [index (step s false),index (step s true)]

def summary (xs : List Bool) : State :=
  if xs = [] then noneYet else if xs = [true] then onlyMatch
  else if true ∈ xs then mixed else misses

theorem extend (xs : List Bool) (b : Bool) :
    step (summary xs) b = summary (xs ++ [b]) := by
  cases xs with
  | nil => cases b <;> rfl
  | cons x xs =>
    cases x <;> cases b <;> by_cases emp : xs = [] <;> by_cases hit : true ∈ xs <;> simp [summary,emp,hit,step]

abbrev Item := Option Bool
def values (xs : List Item) := xs.filterMap id
def run (f : State → Bool → State) (s : State) (xs : List Item) :=
  xs.foldl (fun q x => match x with
    | some b => f q b
    | none => q) s

theorem splitFields (f : State → Bool → State) (s : State) (xs ys : List Item) :
    run f s (xs ++ ys) = run f (run f s xs) ys := List.foldl_append

theorem refine (before : List Bool) (xs : List Item) :
    run step (summary before) xs = summary (before ++ values xs) := by
  induction xs generalizing before with
  | nil => simp [run,values]
  | cons x xs ih =>
    cases x with
    | none => exact ih before
    | some b =>
      change run step (step (summary before) b) xs = _
      rw [extend,ih,List.append_assoc]
      rfl

def offered (s : State) := s = onlyMatch ∨ s = mixed

theorem request (xs : List Item) :
    offered (run step noneYet xs) ↔ some true ∈ xs := by
  change offered (run step (summary []) xs) ↔ _
  rw [refine,List.nil_append]
  have h : true ∈ values xs ↔ some true ∈ xs := by simp [values]
  rw [←h]
  generalize values xs = vs
  by_cases z : vs = []
  · simp [z,offered,summary]
  by_cases one : vs = [true]
  · simp [one,offered,summary]
  by_cases hit : true ∈ vs <;> simp [summary,z,one,hit,offered]

theorem selection (xs : List Item) :
    run step noneYet xs = onlyMatch ↔ values xs = [true] := by
  change run step (summary []) xs = onlyMatch ↔ _
  rw [refine,List.nil_append]
  unfold summary
  split <;> simp_all
  split <;> simp_all

-- The caller shares a quota across field lines, independent of membership.
def charge : Nat → List Item → Option Nat
  | n, [] => some n
  | 0, none::_ => none
  | n+1, none::xs => charge n xs
  | n, some _::xs => charge n xs

theorem charged (n : Nat) (xs : List Item) :
    charge n xs = if xs.count none ≤ n then some (n-xs.count none) else none := by
  induction xs generalizing n with
  | nil => simp [charge]
  | cons x xs ih =>
    cases x <;> cases n <;> simp [charge,ih,List.count_cons]

#print axioms request
#print axioms selection
#print axioms splitFields
#print axioms charged
end Upgrade
