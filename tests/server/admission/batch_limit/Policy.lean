import Std

namespace BatchLimit

-- #210. Count completed polls, not milliseconds. Initially all slots hold
-- silent peers idle for at least 100 ticks. The waiters are already queued.
-- A scan sees a full listener and no pending retirement. Every candidate
-- tried on its first page is claimed, stays silent and releases its slot.
-- Before the next poll the queue fills every vacancy it can. Admitted peers
-- stay connected and are busy or too young to qualify at every later scan.
-- IdleBatch and IdleSweep separately cover outstanding claims and missed pages.
inductive Rule where
  | stock
  | one

def batch (rule : Rule) (eligible : Nat) : Nat :=
  let budget := match rule with
    | .stock => max 1 (min (eligible / 8) 32)
    | .one => 1
  min (min eligible 32) budget

-- The watcher knows only whether someone is waiting. Stop between polls,
-- never partway through a batch just because there was only one waiter.
def displaced (rule : Rule) (slots waiting : Nat) : Nat → Nat
  | 0 => 0
  | polls + 1 =>
    let prior := displaced rule slots waiting polls
    if prior < waiting then prior + batch rule (slots - prior) else prior

def admitted (rule : Rule) (slots waiting polls : Nat) : Nat :=
  min waiting (displaced rule slots waiting polls)

theorem page (rule : Rule) (eligible : Nat) :
    min 1 eligible ≤ batch rule eligible ∧ batch rule eligible ≤ min eligible 32 := by
  cases rule <;> simp only [batch] <;> omega

-- Enough polls serve the entire queue whenever it fits. The original
-- incumbents are the only supply of vacancies in this experiment.
theorem progress (rule : Rule) (slots waiting polls : Nat) :
    min polls (min waiting slots) ≤ admitted rule slots waiting polls ∧
    displaced rule slots waiting polls ≤ slots := by
  unfold admitted
  induction polls with
  | zero => simp [displaced]
  | succ n ih =>
    have bound := page rule (slots - displaced rule slots waiting n)
    rw [displaced]
    split <;> omega

-- For one claim, there are no surplus vacancies, but each new admission
-- while the listener stays full requires another poll.
theorem onePerPoll (slots waiting polls : Nat) :
    displaced .one slots waiting polls = min polls (min waiting slots) := by
  induction polls with
  | zero => simp [displaced]
  | succ n ih =>
    rw [displaced, ih]
    simp only [batch]
    split <;> omega

theorem isolated :
    admitted .stock 128 1 1 = 1 ∧ displaced .stock 128 1 1 = 16 ∧
    admitted .one 128 1 1 = 1 ∧ displaced .one 128 1 1 = 1 := by decide

theorem heldBurst :
    admitted .stock 128 16 1 = 16 ∧ displaced .stock 128 16 1 = 16 ∧
    admitted .one 128 16 1 = 1 ∧ admitted .one 128 16 15 = 15 ∧
    admitted .one 128 16 16 = 16 := by
  unfold admitted
  simp only [onePerPoll]
  decide

#print axioms page
#print axioms progress
#print axioms onePerPoll
#print axioms isolated
#print axioms heldBurst
end BatchLimit
