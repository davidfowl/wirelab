import Std

namespace ShortPoll

-- #228. One continuous watcher, at most one claim per poll. Count nominal
-- milliseconds with exact timers and zero scan cost. This is the time of
-- selection, not acceptance or a reply. Neither rule changes the age floor.
inductive Rule where
  | fixed
  | short

inductive Result where
  | claim
  | outstanding
  | miss

def delay : Rule → Result → Nat
  | .short, .claim => 10
  | _, _ => 100

-- Outcomes in order, excluding the poll whose time we ask for.
def nextPoll (rule : Rule) : List Result → Nat
  | [] => 100
  | r :: rest => delay rule r + nextPoll rule rest

theorem appendPoll (rule : Rule) (history : List Result) (r : Result) :
    nextPoll rule (history ++ [r]) = nextPoll rule history + delay rule r := by
  induction history with
  | nil => simp [nextPoll, Nat.add_comm]
  | cons _ _ ih => simp [nextPoll, ih, Nat.add_assoc]

theorem reset (history : List Result) (r : Result) (failed : r ≠ .claim) :
    nextPoll .short (history ++ [r]) = nextPoll .short history + 100 := by
  rw [appendPoll]
  cases r <;> simp_all [delay]

-- A full listener, a sustained queue, and enough already eligible silent
-- incumbents. Each poll claims one and that claim resolves before the next
-- poll. A queued client immediately fills each vacancy. Index from one.
def ideal (rule : Rule) (ordinal : Nat) :=
  nextPoll rule (List.replicate (ordinal - 1) .claim)

theorem timing (n : Nat) :
    ideal .short (n + 1) = 100 + 10 * n ∧
    ideal .fixed (n + 1) = 100 + 100 * n := by
  simp only [ideal, Nat.add_sub_cancel]
  induction n with
  | zero => decide
  | succ n ih =>
    simp only [List.replicate_succ, nextPoll, delay]
    omega

theorem burst :
    ideal .short 16 = 250 ∧ ideal .fixed 16 = 1600 ∧
    ideal .short 17 = 260 ∧ ideal .fixed 17 = 1700 := by decide

-- Same horizon (inclusive), sustained demand. Each successful selection
-- needs a scan. This counts scans, without inferring actual CPU expense.
theorem scansBy250 (n : Nat) :
    (ideal .short (n + 1) ≤ 250 ↔ n < 16) ∧
    (ideal .fixed (n + 1) ≤ 250 ↔ n < 2) := by
  rw [(timing n).1, (timing n).2]
  omega

-- The first claim stays outstanding until 120. The short watcher spends
-- a scan at 110 blocked by that claim. Even with another eligible peer,
-- its second success can be later than the fixed watcher's second success.
def second (rule : Rule) (resolved : Fin 211) : Nat :=
  let poll := nextPoll rule [.claim]
  if poll < resolved.val then nextPoll rule [.claim, .outstanding] else poll

theorem blocked :
    ideal .short 2 = 110 ∧ second .short 120 = 210 ∧
    second .fixed 120 = 200 ∧ second .short 120 > second .fixed 120 := by decide

#print axioms appendPoll
#print axioms reset
#print axioms timing
#print axioms burst
#print axioms scansBy250
#print axioms blocked
end ShortPoll
