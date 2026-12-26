import Std

namespace BudgetRetry

-- #156. A decision records success and the balance at its linearization
-- point, before any later reservations or returns by other callers.
structure Result where
  granted : Bool
  remaining : Nat
  deriving DecidableEq

def conserved (bytes free : Nat) (out : Result) : Prop :=
  out.remaining + (if out.granted then bytes else 0) = free

-- Independent rule for one atomic operation. No loop or contention here.
def legal (bytes free : Nat) (out : Result) : Prop :=
  conserved bytes free out ∧ (out.granted = true ↔ bytes ≤ free)

-- The first balance is the volatile load. Each subsequent balance is the
-- actual value at a strong CompareExchange, which may match even after
-- intervening changes. Unused suffixes do not affect a completed call.
-- An empty list means no further interference, so a scheduled attempt
-- would see the same balance. Assume nonnegative representable counts,
-- atomic observations on one counter and eventual scheduling. No claim
-- about starvation under unbounded contention or compiled code identity.
def run (bytes free : Nat) : List Nat → Result
  | [] => if bytes ≤ free then ⟨true, free - bytes⟩ else ⟨false, free⟩
  | actual :: rest =>
    if bytes ≤ free then
      if actual = free then ⟨true, free - bytes⟩
      else run bytes actual rest
    else ⟨false, free⟩

-- A refusal needs an observed shortage. Success needs an observed
-- balance covering the debit, with exactly that many bytes removed.
theorem linearizes (bytes free : Nat) (xs : List Nat) :
    ∃ before ∈ free :: xs, legal bytes before (run bytes free xs) := by
  induction xs generalizing free with
  | nil =>
    refine ⟨free, by simp, ?_⟩
    by_cases h : bytes ≤ free <;> simp [run, legal, conserved, h] <;> omega
  | cons actual rest ih =>
    by_cases h : bytes ≤ free
    · by_cases same : actual = free
      · refine ⟨free, by simp, ?_⟩
        simp [run, legal, conserved, same, h]
      · obtain ⟨b, mem, ok⟩ := ih actual
        exact ⟨b, List.mem_cons_of_mem free mem, by simpa [run, h, same] using ok⟩
    · exact ⟨free, by simp, by simp [run, legal, conserved, h]⟩

-- Continuous fit implies fit at these samples. No converse is assumed.
theorem continuous (bytes free : Nat) (xs : List Nat)
    (fits : ∀ b ∈ free :: xs, bytes ≤ b) :
    (run bytes free xs).granted = true := by
  obtain ⟨b, mem, ok⟩ := linearizes bytes free xs
  exact ok.2.mpr (fits b mem)

-- One competing three-byte reservation wins before the two-byte CAS.
example : run 2 4 [1] = ⟨false, 1⟩ := by decide
example : run 2 5 [2] = ⟨true, 0⟩ := by decide
example : run 2 6 [3] = ⟨true, 1⟩ := by decide

-- An immediate refusal on a lost CAS preserves every byte, including
-- the winner's charge, but cannot be placed at any observed balance.
def giveUp (bytes free actual : Nat) : Result :=
  if bytes ≤ free ∧ actual ≠ free then ⟨false, actual⟩ else run bytes free []

theorem falseRefusal (capacity : Nat) (fits : 5 ≤ capacity) :
    let out := giveUp 2 capacity (capacity - 3)
    conserved 2 (capacity - 3) out ∧ out.remaining + 3 = capacity ∧
    ¬ ∃ b ∈ [capacity, capacity - 3], legal 2 b out := by
  have enough : 2 ≤ capacity := by omega
  have changed : capacity - 3 ≠ capacity := by omega
  simp [giveUp, enough, changed, conserved, legal]
  omega

#print axioms linearizes
#print axioms continuous
#print axioms falseRefusal
end BudgetRetry
