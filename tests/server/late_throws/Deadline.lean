import Std

namespace Deadline

-- Ordinary exceptions thrown by a committed callback, including its own
-- IOException. No prior transport failure, duplex input or token exception.
-- Monotonic samples are TimeSpan ticks relative to one arbitrary origin.
inductive Kind where
  | producer | connect | upgrade
  deriving DecidableEq

inductive Outcome where
  | ApplicationFailed | ResponseTimeout | HandoffTimeout | Cancelled | TransportFailed
  deriving DecidableEq

def timeout : Kind → Outcome
  | .producer => .ResponseTimeout
  | .connect | .upgrade => .HandoffTimeout

-- The harness can withhold timer delivery at and beyond the deadline.
-- Only host cancellation and timer delivery can signal this linked token.
abbrev Samples (start budget now : Nat) (fired cancel token : Bool) : Prop :=
  start ≤ now ∧ 0 < budget ∧ (fired = true → budget ≤ now - start) ∧
    token = (fired || cancel)

-- Independent specification at first observation. Host cancellation already
-- in effect has priority. The absolute boundary includes equality regardless
-- of whether the timer has delivered a signal.
abbrev Observed (k : Kind) (start budget now : Nat) (fired cancel token : Bool)
    (result : Outcome) : Prop :=
  Samples start budget now fired cancel token ∧
  ((cancel = true ∧ result = .Cancelled) ∨
   (cancel = false ∧ now < start + budget ∧ result = .ApplicationFailed) ∨
   (cancel = false ∧ start + budget ≤ now ∧ result = timeout k))

def select (k : Kind) (start budget now : Nat) (cancel token : Bool) : Outcome :=
  if cancel then .Cancelled
  else if token || decide (budget ≤ now - start) then timeout k
  else .ApplicationFailed

theorem decision (k : Kind) (start budget now : Nat) (fired cancel token : Bool)
    (result : Outcome) (valid : Samples start budget now fired cancel token) :
    Observed k start budget now fired cancel token result ↔
      result = select k start budget now cancel token := by
  rw [Observed, and_iff_right valid]
  obtain ⟨order, _, signal, rfl⟩ := valid
  cases cancel
  · by_cases due : budget ≤ now - start
    · have late : start + budget ≤ now := by omega
      simp [select, due, late, Nat.not_lt.mpr late]
    · have early : now < start + budget := by omega
      have held : fired = false := by cases fired <;> simp_all
      simp [select, due, held, early, Nat.not_le.mpr early]
  · simp [select]

-- Model one active exchange. Once an outcome is recorded, later signals,
-- timeout observations and teardown failures must not change its counter.
def settle (saved : Option Outcome) (next : Outcome) : Option Outcome :=
  if saved.isSome then saved else some next

theorem firstCause (result : Outcome) (later : List Outcome) :
    (result :: later).foldl settle none = some result := by
  change later.foldl settle (some result) = some result
  induction later with
  | nil => rfl
  | cons _ _ ih => exact ih

-- Identical live token, different required outcomes one tick apart.
theorem tokenAlone (k : Kind) :
    ¬ ∃ f : Bool → Outcome, ∀ t, Observed k 0 1000000 t false false false (f false) := by
  rintro ⟨f, h⟩
  have before := h 999999
  have equal := h 1000000
  cases k <;> simp [Observed, Samples, timeout] at before equal <;> simp [before] at equal

-- #53 and #193. For an ordinary throw, the listener drains a producer
-- whose token was live at catch. A switched protocol has its own owner.
def drain (k : Kind) (token : Bool) : Bool :=
  k == .producer && !token

-- Both paths through RunSessionAsync: an application failure count, or
-- the application exception marker retained when the timer has yet to fire.
theorem route (k : Kind) (start budget now : Nat) (fired cancel token : Bool)
    (result : Outcome) (h : Observed k start budget now fired cancel token result) :
    (k = .producer ∧ (result = .ApplicationFailed ∨ token = false)) ↔
      drain k token = true := by
  rw [(decision k start budget now fired cancel token result h.1).mp h, h.1.2.2.2]
  cases k <;> cases cancel <;> cases fired <;> simp [drain, select, timeout]

-- At equality the same counter admits both a delivered and a held timer.
theorem counterAlone :
    ¬ ∃ f : Outcome → Bool, ∀ fired token result,
      Observed .producer 0 1 1 fired false token result →
        f result = drain .producer token := by
  rintro ⟨f, h⟩
  have held := h false false .ResponseTimeout (by unfold Observed Samples; decide)
  have sent := h true true .ResponseTimeout (by unfold Observed Samples; decide)
  simp [drain, held] at sent

#print axioms decision
#print axioms firstCause
#print axioms tokenAlone
#print axioms route
#print axioms counterAlone
end Deadline
