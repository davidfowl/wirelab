import Std

namespace FirstClaim

-- #222. A fresh watcher has no successful claim. A negative poll clears
-- that history. A positive poll with no success cannot consume the cap.
inductive Rule where
  | stock
  | first
  | one

def remember (prior restart waiting : Bool) (claims : Nat) : Bool :=
  waiting && ((prior && !restart) || decide (0 < claims))

theorem reset (prior restart : Bool) :
    remember prior restart false 0 = false ∧
    remember prior true true 0 = false ∧
    remember prior false true 0 = prior ∧
    remember prior restart true 1 = true := by
  cases prior <;> cases restart <;> decide

def budget (rule : Rule) (warm : Bool) (eligible : Nat) : Nat :=
  let stock := max 1 (min (eligible / 8) 32)
  match rule with
  | .stock => stock
  | .first => if warm then stock else 1
  | .one => 1

def batch (rule : Rule) (warm : Bool) (eligible : Nat) : Nat :=
  min (min eligible 32) (budget rule warm eligible)

theorem bounds (rule : Rule) (warm : Bool) (eligible : Nat) :
    1 ≤ budget rule warm eligible ∧ budget rule warm eligible ≤ 32 ∧
    min 1 eligible ≤ batch rule warm eligible ∧
    batch rule warm eligible ≤ min eligible 32 := by
  cases rule <;> cases warm <;> simp [batch, budget] <;> omega

-- As in #210, every original peer is eligible and silent. Every attempted
-- claim succeeds and resolves before the next poll. Already queued clients
-- fill vacancies up to demand, stay connected and never become eligible.
-- No further arrivals. Polls count scans, not units of elapsed time.
-- A restart (before a scan) is an external choice, indexed from zero.
def run (rule : Rule) (restart : Nat → Bool) (slots waiting : Nat) : Nat → Nat × Bool
  | 0 => (0, false)
  | n + 1 =>
    let prev := run rule restart slots waiting n
    if prev.1 < waiting then
      let claims := batch rule (prev.2 && !restart n) (slots - prev.1)
      (prev.1 + claims, remember prev.2 (restart n) true claims)
    else (prev.1, remember prev.2 (restart n) false 0)

theorem progress (rule : Rule) (restart : Nat → Bool) (slots waiting polls : Nat) :
    let displaced := (run rule restart slots waiting polls).1
    min polls (min waiting slots) ≤ min displaced waiting ∧ displaced ≤ slots := by
  induction polls with
  | zero => simp [run]
  | succ n ih =>
    let prev := run rule restart slots waiting n
    have page := bounds rule (prev.2 && !restart n) (slots - prev.1)
    simp only [run] at *
    split <;> simp only <;> unfold prev at page <;> omega

-- A restart on every poll erases the distinction from a fixed cap of one.
theorem repeatedRestart (slots waiting polls : Nat) :
    run .first (fun _ => true) slots waiting polls =
      run .one (fun _ => true) slots waiting polls := by
  induction polls with
  | zero => rfl
  | succ n ih => simp [run, ih, batch, budget]

theorem onePerPoll (restart : Nat → Bool) (slots waiting polls : Nat) :
    (run .one restart slots waiting polls).1 = min polls (min waiting slots) := by
  induction polls with
  | zero => simp [run]
  | succ n ih =>
    rw [run]
    simp only [ih, batch, budget]
    split <;> simp only <;> omega

-- With one continuous watcher, report (displaced, admitted).
def totals (rule : Rule) (waiting polls : Nat) : Nat × Nat :=
  let displaced := (run rule (fun _ => false) 128 waiting polls).1
  (displaced, min displaced waiting)

theorem isolated :
    totals .stock 1 1 = (16, 1) ∧ totals .first 1 1 = (1, 1) ∧
    totals .one 1 1 = (1, 1) := by decide

theorem burst :
    totals .stock 16 1 = (16, 16) ∧ totals .first 16 1 = (1, 1) ∧
    totals .first 16 2 = (16, 16) ∧ totals .one 16 2 = (2, 2) ∧
    totals .one 16 16 = (16, 16) := by decide

-- A second positive poll does not certify a large backlog. The second
-- batch can claim 127 / 8 = 15 peers for just one remaining waiter.
theorem smallBurst :
    totals .first 2 1 = (1, 1) ∧ totals .first 2 2 = (16, 2) ∧
    totals .stock 2 1 = (16, 2) ∧ totals .one 2 2 = (2, 2) := by decide

-- Sharp over the whole successful-scan model at the listener's default
-- capacity. The first scan takes one. If another scan is needed, at most
-- 127 peers remain eligible, so it takes at most 15 for at least one waiter.
theorem excess (restart : Nat → Bool) (waiting polls : Nat) :
    (run .first restart 128 waiting polls).1 - waiting ≤ 14 := by
  induction polls with
  | zero => simp [run]
  | succ n ih =>
    have served := progress .first restart 128 waiting n
    rw [run]
    split
    · cases n with
      | zero => simp [run, batch, budget] <;> omega
      | succ n =>
        simp only [batch, budget]
        split <;> omega
    · exact ih

theorem stockExcess (restart : Nat → Bool) (waiting polls : Nat) :
    (run .stock restart 128 waiting polls).1 - waiting ≤ 15 := by
  induction polls with
  | zero => simp [run]
  | succ n ih =>
    rw [run]
    split
    · simp only [batch, budget]
      omega
    · exact ih

theorem worstCase :
    (totals .first 2 2).1 - 2 = 14 ∧ (totals .stock 1 1).1 - 1 = 15 := by decide

-- After admitting one busy arrival, the next positive poll can look
-- identical with one or fifteen more waiting. A policy that sees only
-- that bit must choose the same number of successful claims in both
-- cases. Covering fifteen immediately creates at least fourteen excess
-- vacancies in the smaller case. Even the best compromise loses seven
-- on at least one side of this particular two-poll comparison.
theorem secondPoll (claims : Nat) :
    (15 ≤ claims → 14 ≤ claims - 1) ∧
    7 ≤ max (claims - 1) (15 - claims) := by
  omega

theorem balanced :
    max (8 - 1 : Nat) (15 - 8) = 7 := by decide

#print axioms secondPoll
#print axioms balanced
#print axioms reset
#print axioms bounds
#print axioms progress
#print axioms repeatedRestart
#print axioms onePerPoll
#print axioms isolated
#print axioms burst
#print axioms smallBurst
#print axioms excess
#print axioms stockExcess
#print axioms worstCase
end FirstClaim
