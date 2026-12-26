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
-- Once the first claim succeeds, every outstanding observation adds
-- 100 ms. Resolution is visible at the start of tick 'resolved'.
def second (rule : Rule) (resolved : Nat) : Nat :=
  let first := nextPoll rule [.claim]
  first + 100 * ((resolved + 99 - first) / 100)

theorem opportunity (rule : Rule) (n : Nat) :
    nextPoll rule (.claim :: List.replicate n .outstanding) =
      nextPoll rule [.claim] + 100 * n := by
  induction n with
  | zero => simp
  | succ n ih =>
    simp only [List.replicate_succ, nextPoll, delay] at *
    omega

-- This is exactly the first poll that can make another claim.
theorem earliest (rule : Rule) (resolved : Nat) :
    resolved ≤ second rule resolved ∧
    (∃ n, second rule resolved = nextPoll rule (.claim :: List.replicate n .outstanding)) ∧
    ∀ n, resolved ≤ nextPoll rule (.claim :: List.replicate n .outstanding) →
      second rule resolved ≤ nextPoll rule (.claim :: List.replicate n .outstanding) := by
  simp only [opportunity, second]
  exact ⟨by omega, ⟨_, rfl⟩, by intro n h; omega⟩

-- For each 100-tick cycle after the initial poll, visibility on ticks
-- 1..10 saves 90 ms. Visibility on ticks 11..100 costs 10 ms.
theorem reversal (resolved : Nat) (afterFirst : 100 < resolved) :
    if (resolved - 101) % 100 < 10 then
      second .short resolved + 90 = second .fixed resolved
    else second .short resolved = second .fixed resolved + 10 := by
  simp only [second, nextPoll, delay]
  split <;> omega

theorem blocked :
    ideal .short 2 = 110 ∧ second .short 120 = 210 ∧
    second .fixed 120 = 200 ∧ second .short 120 > second .fixed 120 := by decide

#print axioms appendPoll
#print axioms reset
#print axioms timing
#print axioms burst
#print axioms scansBy250
#print axioms earliest
#print axioms reversal
#print axioms blocked
end ShortPoll
