import ReadShutdown

namespace ReaderDeadlines
open Shutdown

-- At stop, the host has one grace clock. Each admitted reader brings its
-- own body clock, including time spent waiting before the stop signal.
structure Reader where
  limit : Nat
  positive : 0 < limit
  prior : List Nat

def cutoff (grace : Nat) (reader : Reader) : Nat :=
  min grace (reader.limit - reader.prior.sum)

variable {S : Type} {step : S → Event → S}
  {left : S → Nat} {live : S → Nat → Prop}

def permitted (step : S → Event → S) (live : S → Nat → Prop)
    (readers : Nat → Reader) (s : S) (xs : List Event) (i : Nat) : Prop :=
  live (xs.foldl step s) i ∧
  PhaseClock.remaining (readers i).limit ((readers i).prior ++ xs.map duration) ≠ none

-- The initial live set can have any size. All readers see the same trace.
theorem cutoffs (r : Refines step left live) (readers : Nat → Reader)
    (s : S) (xs : List Event) (valid : ∀ i, live s i → 0 < left s) :
    ∀ i, permitted step live readers s xs i ↔
      live s i ∧ .retire i ∉ xs ∧ (xs.map duration).sum < cutoff (left s) (readers i) :=
  fun i => ReadShutdown.permitted r s i xs (valid i)
    (readers i).limit (readers i).positive (readers i).prior

private theorem sumAppend (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons x xs ih => simp [ih, Nat.add_assoc]

-- Insert progress, an attempted admission, or a different retirement at
-- any point. Keep all ticks, including the time the event actually took.
theorem independent (r : Refines step left live) (readers : Nat → Reader) (s : S)
    (valid : ∀ i, live s i → 0 < left s) (i : Nat) (before after : List Event)
    (e : Event) (instant : duration e = 0) (other : e ≠ .retire i) :
    permitted step live readers s (before ++ e :: after) i ↔
    permitted step live readers s (before ++ after) i := by
  rw [cutoffs r readers s _ valid i, cutoffs r readers s _ valid i]
  simp [instant, Ne.symm other, sumAppend]

-- No suffix, even a valid last byte or trailer, revives a failed time gate.
theorem noRenewal (r : Refines step left live) (readers : Nat → Reader) (s : S)
    (valid : ∀ i, live s i → 0 < left s) (i : Nat) (before after : List Event)
    (denied : ¬ permitted step live readers s before i) :
    ¬ permitted step live readers s (before ++ after) i := by
  rw [cutoffs r readers s _ valid i] at denied ⊢
  simp only [List.mem_append, not_or, List.map_append, sumAppend]
  rintro ⟨admitted, ⟨openBefore, _⟩, lt⟩
  exact denied ⟨admitted, openBefore, by omega⟩

inductive Result where
  | finished | bodyExpired | graceExpired
  deriving DecidableEq

-- Isolate timeout decisions. A valid body ends at the given offset after
-- stop, or never ends. No unrelated failure occurs. Grace wins a tie.
def outcome (grace : Nat) (reader : Reader) (endAt : Option Nat) : Result :=
  if endAt.getD grace < cutoff grace reader then .finished
  else if reader.limit - reader.prior.sum < grace then .bodyExpired
  else .graceExpired

-- Connect this terminal decision to both live host and decoder observations
-- just before retiring an exchange whose valid last byte is offered now.
theorem terminal (r : Refines step left live) (readers : Nat → Reader) (s : S)
    (valid : ∀ i, live s i → 0 < left s) (i : Nat) (xs : List Event)
    (admitted : live s i) (openBefore : .retire i ∉ xs) :
    outcome (left s) (readers i) (some (xs.map duration).sum) = .finished ↔
      permitted step live readers s xs i := by
  rw [cutoffs r readers s _ valid i]
  simp [outcome, admitted, openBefore]
  split <;> simp_all

-- Attribute a timeout using the original body limit. An absent end is
-- observed through grace. A body expiry can occur strictly before grace.
theorem expiration (grace : Nat) (positive : 0 < grace) (reader : Reader)
    (endAt : Option Nat) :
    (outcome grace reader endAt = .bodyExpired ↔
      reader.limit < reader.prior.sum + grace ∧
      reader.limit ≤ reader.prior.sum + endAt.getD grace) ∧
    (outcome grace reader endAt = .graceExpired ↔
      reader.prior.sum + grace ≤ reader.limit ∧ grace ≤ endAt.getD grace) := by
  unfold outcome cutoff
  split
  · simp; omega
  · split <;> simp <;> omega

-- Mistaken policy: apply the earliest cutoff to every reader at stop.
def earliest (grace : Nat) (readers : List Reader) : Nat :=
  readers.foldl (fun deadline reader => cutoff deadline reader) grace

theorem singleton (grace elapsed : Nat) (reader : Reader) :
    elapsed < earliest grace [reader] ↔
      elapsed < grace ∧ reader.prior.sum + elapsed < reader.limit := by
  simp [earliest, cutoff]
  omega

-- Stop at t=1200. Reader 1 began at t=0. Readers 2 and 3 just started.
-- Offsets 300 and 1500 correspond to absolute times 1500 and 2700.
def old : Reader := ⟨2400, by decide, [1200]⟩
def young : Reader := ⟨2400, by decide, []⟩

theorem finishPlan :
    outcome 1800 old none = .bodyExpired ∧
    outcome 1800 young (some 300) = .finished ∧
    outcome 1800 young (some 1500) = .finished := by decide

theorem expirePlan :
    outcome 1800 old none = .bodyExpired ∧
    outcome 1800 young (some 1500) = .finished ∧
    outcome 1800 young none = .graceExpired ∧
    outcome 1800 young (some 1800) = .graceExpired := by decide

theorem earliestFails :
    earliest 1800 [old, young, young] = 1200 ∧
    ¬ 1500 < earliest 1800 [old, young, young] ∧
    1500 < cutoff 1800 young := by decide

#print axioms cutoffs
#print axioms independent
#print axioms noRenewal
#print axioms terminal
#print axioms expiration
#print axioms singleton
#print axioms finishPlan
#print axioms expirePlan
#print axioms earliestFails
end ReaderDeadlines
