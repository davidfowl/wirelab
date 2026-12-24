import GateIL
import BudgetGateBytes

namespace BudgetGateIL
open Expect BudgetBytes

-- Restricted normal-path decoder. The extractor resolves branches and
-- metadata. The integer semantics below apply to nonnegative Int32 inputs.
def shape : Bool :=
  body == [4,31,bound,47,35,2,22,254,3,3,31,100,46,19,3,31,102,50,8,
    3,32,200,0,0,0,50,3,24,43,4,23,43,1,22,40] ++ lookup ++ [42,24,42] &&
  start == [2,22,125] ++ counter &&
  advance == [2,123] ++ counter ++ [13,2,9,23,88,125] ++ counter &&
  test == [2,123] ++ counter ++ [31,bound] && branch == [62] &&
  release == [37,123] ++ status ++ [19,11,37,123] ++ mode ++ [19,12,123] ++ size ++
    [19,13,2,123] ++ sent ++ [17,11,2,123] ++ counter ++ [40] ++ step ++
    [37,23,51,43,2,7,2,123] ++ source ++ [2,123] ++ buf ++ [2,123] ++ first ++
    [2,123] ++ trace ++ [40] ++ send ++ [125] ++ writer ++ [2,23,125] ++ sent

def execute (done : Bool) (s i : Nat) : Option Nat :=
  if !shape then none
  else if i ≥ bound then some 2
  else GateIL.execute done
    (if s = 100 then .grant else if s < 102 then .terminal
     else if s < 200 then .hint else .terminal)

theorem decoded : shape = true := by rfl
theorem quota : bound = limit := by rfl

theorem rule (done : Bool) (s i : Nat) :
    execute done s i =
    if i < limit then GateIL.execute done (classify s) else some 2 := by
  by_cases h : i < limit
  · simp only [execute,decoded,quota,classify,if_pos h,if_neg (Nat.not_le.mpr h)]
    by_cases a : s = 100
    · simp [a]
    by_cases b : s < 102
    · simp [a,b,Nat.not_le.mpr b]
    · simp [a,b,Nat.le_of_not_lt b]
  · simp [execute,decoded,quota,h,Nat.le_of_not_lt h]

theorem last : execute false 100 15 = some 1 := by rfl
theorem late : execute false 100 16 = some 2 := by rfl

-- Compose the fragments over successfully read heads. Count only
-- authorizations, independent of the success of a subsequent write.
def run (done : Bool) (i : Nat) : List Nat → Option Nat
  | [] => some 0
  | s :: xs =>
    match execute done s i with
    | some 0 => run done (i+1) xs
    | some 1 => (run true (i+1) xs).map (1 + ·)
    | some 2 => some 0
    | _ => none

theorem simulation (xs : List Nat) (done : Bool) (i : Nat) :
    run done i xs = GateIL.run done ((xs.take (limit-i)).map classify) := by
  induction xs generalizing done i with
  | nil => simp [run, GateIL.run]
  | cons s xs ih =>
    rw [run, rule]
    by_cases h : i < limit
    · rw [if_pos h, show limit-i = (limit-(i+1))+1 by omega,
          List.take_succ_cons, List.map_cons, GateIL.run]
      simp only [ih]
      rfl
    · rw [if_neg h, show limit-i = 0 by omega]
      rfl

theorem exactly (xs : List Nat) :
    run false 0 xs = some 1 ↔ permitted ((xs.take 16).map classify) := by
  rw [simulation, GateIL.releaseIff]
  rfl

theorem onceOnly (xs : List Nat) : ∃ n, run false 0 xs = some n ∧ n ≤ 1 := by
  rw [simulation]
  exact GateIL.atMostOnce _

#print axioms decoded
#print axioms quota
#print axioms rule
#print axioms late
#print axioms exactly
#print axioms onceOnly
end BudgetGateIL
