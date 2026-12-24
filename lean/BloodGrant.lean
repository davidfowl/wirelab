import GrantBridge
import BloodGrantBytes

namespace BloodGrant
open BloodGrantBytes Expect

def index (sent : Bool) (status : Nat) : Nat :=
  (if sent then 3 else 0) +
  (if status = grant then 0 else if firstHint ≤ status ∧ status < firstFinal then 1 else 2)

-- The matched IR uses add nuw and an inbounds GEP into [6 x i8].
theorem address (sent : Bool) (status : Nat) :
    index sent status < 6 ∧ index sent status < 2^64 := by
  unfold index
  split <;> split <;> try split
  all_goals decide

def step (sent : Bool) (status seen : Nat) : Option Nat :=
  if seen ≥ quota then some 2 else cells[index sent status]?

theorem decision (sent : Bool) (status seen : Nat) :
    step sent status seen = BudgetGateIL.execute sent status seen := by
  rw [BudgetGateIL.rule, GateIL.lookup]
  unfold step index quota grant firstHint firstFinal limit classify
  by_cases a : seen < 16
  · rw [if_neg (Nat.not_le.mpr a),if_pos a]
    cases sent <;> by_cases b : status = 100 <;> by_cases c : 102 ≤ status ∧ status < 200 <;> simp [b,c] <;> rfl
  · rw [if_pos (Nat.le_of_not_lt a),if_neg a]

theorem contract (sent : Bool) (status seen action : Nat) (h : 100 ≤ status) :
    grantSpec sent status seen action ↔ step sent status seen = some action := by
  rw [decision,GrantBridge.agreement _ _ _ _ h]

-- The abstract driver supplies the prior count and records a release
-- immediately, even if a later write fails. This is an assumption on callers.
def run (sent : Bool) (seen : Nat) : List Nat → Option Nat
  | [] => some 0
  | s :: xs =>
    match step sent s seen with
    | some 0 => run sent (seen+1) xs
    | some 1 => (run true (seen+1) xs).map (1 + ·)
    | some 2 => some 0
    | _ => none

theorem driver (xs : List Nat) (sent : Bool) (seen : Nat) :
    run sent seen xs = BudgetGateIL.run sent seen xs := by
  induction xs generalizing sent seen with
  | nil => rfl
  | cons s xs ih => rw [run,BudgetGateIL.run,decision]; simp only [ih]; rfl

theorem release (xs : List Nat) :
    (∃ n, run false 0 xs = some n ∧ n ≤ 1) ∧
    (run false 0 xs = some 1 ↔ permitted ((xs.take 16).map classify)) := by
  rw [driver]
  exact ⟨BudgetGateIL.onceOnly xs,BudgetGateIL.exactly xs⟩

theorem trace (t : GrantBridge.Trace false 0 xs n) :
    run false 0 xs = some n ∧ BudgetGateIL.run false 0 xs = some n ∧ n ≤ 1 := by
  rw [driver]
  exact ⟨GrantBridge.driver t,GrantBridge.driver t,(GrantBridge.release t).1⟩

#print axioms address
#print axioms decision
#print axioms contract
#print axioms driver
#print axioms release
#print axioms trace
end BloodGrant
