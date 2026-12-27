import Std

namespace Guard

/- One generation starts with all workers waiting. We track only availability
and active cleanups. No dispatch, exits or unrelated counter changes. Each
successful fetch_update tests and decrements in one atomic step. We allow
arbitrary retries and returns, without assuming any task ever runs. This
does not verify machine atomics, memory ordering, or scheduling. -/

def reserve (free cleaning : Nat) : Nat × Nat :=
  if free > 1 then (free - 1, cleaning + 1) else (free, cleaning)

inductive History (workers : Nat) : Nat → Nat → Prop where
  | start : History workers workers 0
  | attempt : History workers f c →
      History workers (reserve f c).1 (reserve f c).2
  | finish : History workers f (c + 1) → History workers (f + 1) c

theorem available (h : History workers free cleaning) (nonempty : 0 < workers) :
    0 < free ∧ free + cleaning = workers := by
  induction h with
  | start => omega
  | attempt _ ih => unfold reserve; split <;> simp only <;> omega
  | finish _ ih => omega

theorem single (h : History 1 free cleaning) :
    free = 1 ∧ cleaning = 0 ∧ reserve free cleaning = (1, 0) := by
  have := available h (by decide)
  have hf : free = 1 := by omega
  have hc : cleaning = 0 := by omega
  subst free cleaning
  decide

-- Both workers saw two before either subtracted. The second acts on a
-- stale approval even though only one remains. Neither subtraction wraps.
def splitClaim (seen free : Nat) : Nat :=
  if seen > 1 then free - 1 else free

theorem staleApproval :
    splitClaim 2 2 = 1 ∧ splitClaim 2 (splitClaim 2 2) = 0 ∧
    reserve 2 0 = (1, 1) ∧ reserve 1 1 = (1, 1) := by decide

end Guard
