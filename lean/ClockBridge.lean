import ClockSpec
import PhaseClock

namespace ClockBridge

-- The transport treats a zero timeout as expired and never arms a zero timer.
def admit (n : Nat) : Option Nat := if n = 0 then none else some n

theorem unique (limit elapsed result : Nat) :
    clockSpec limit elapsed result ↔ result = limit - elapsed := by
  unfold clockSpec
  omega

-- The native function receives elapsed time since entry. The independent
-- phase spec instead debits each interval of progress in turn.
theorem agreement (limit : Nat) (positive : 0 < limit) (fits : limit < 2^64)
    (gaps : List Nat) (result : Nat) :
    clockSpec limit (min gaps.sum (2^64 - 1)) result ↔
      admit result = PhaseClock.remaining limit gaps := by
  rw [unique, PhaseClock.absolute _ positive]
  unfold admit
  split <;> split <;> simp <;> omega

-- In particular a timely read followed by a late wakeup cannot be admitted.
theorem late (limit : Nat) (fits : limit < 2^64) (before wait result : Nat)
    (due : limit ≤ before + wait)
    (checked : clockSpec limit (min (before + wait) (2^64 - 1)) result) :
    admit result = none := by
  rw [unique] at checked
  have : result = 0 := by omega
  simp [admit, this]

-- Two calls can each meet the translated Rattle contract and still give
-- opposite admission decisions. Characterize exactly those refills.
theorem staleSample (limit : Nat) (fits : limit < 2^64)
    (before wait first last : Nat)
    (initial : clockSpec limit (min before (2^64 - 1)) first)
    (completed : clockSpec limit (min (before + wait) (2^64 - 1)) last) :
    (admit first ≠ none ∧ admit last = none) ↔
      before < limit ∧ limit ≤ before + wait := by
  rw [unique] at initial completed
  simp [admit]
  omega

-- With a live pre-read sample the wait can be zero or exactly the
-- remaining time. A rule that sees only the first sample cannot give
-- the right answer to both, even if it always errs on the safe side.
theorem needCompletion (limit before : Nat) (live : before < limit) :
    ¬ ∃ allow : Bool, ∀ wait : Nat, (allow = true ↔ before + wait < limit) := by
  rintro ⟨allow, correct⟩
  have immediate := (correct 0).mpr (by omega)
  have tie := (correct (limit - before)).mp immediate
  omega

-- A live pre-check allowed setup to start. Setup failure ends the operation
-- immediately. Only a completed read can fail the post-read deadline check.
inductive FailedAt where
  | setup
  | read

def reportsTimeout (op : FailedAt) (left : Nat) : Prop :=
  op = .read ∧ left = 0

theorem failureAgreement (limit : Nat) (positive : 0 < limit) (fits : limit < 2^64)
    (op : FailedAt) (gaps : List Nat) (result : Nat)
    (checked : clockSpec limit (min gaps.sum (2^64 - 1)) result) :
    reportsTimeout op result ↔ op = .read ∧ PhaseClock.remaining limit gaps = none := by
  rw [← (agreement limit positive fits gaps result).mp checked]
  cases result <;> simp [reportsTimeout, admit]

-- At equality, even the exact elapsed time and errno together cannot
-- identify the outcome without knowing which operation failed.
theorem operationMatters (limit errno : Nat) :
    ¬ ∃ classify : Nat → Nat → Bool, ∀ op : FailedAt, ∀ elapsed : Nat,
      (classify errno elapsed = true ↔ op = .read ∧ limit ≤ elapsed) := by
  rintro ⟨classify, correct⟩
  have yes := (correct .read limit).mpr ⟨rfl, Nat.le_refl _⟩
  have no := (correct .setup limit).mp yes
  cases no.1

#print axioms failureAgreement
#print axioms operationMatters
#print axioms staleSample
#print axioms needCompletion
#print axioms unique
#print axioms agreement
#print axioms late
end ClockBridge
