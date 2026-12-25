import Std

/-!
# Which work must finish before grace expires? (#82)

Local policy for a successful stop. The unit of time is elapsed nanoseconds
since that stop. A slot is occupied from insertion of a peer until removal,
including any final socket cleanup. An acceptor in poll still needs joining.

This models State.retire and GracefulServer.monitor in src/rattle/src/shutdown.rs.
Assumptions at the state lock:
* Stop closes admission. Each occupied slot produces exactly one retirement.
* Removing a peer and sampling the remaining budget are one observation.
  A later drop of the same worker finds an empty slot.
* The clock never goes backwards. The one grace budget never restarts.

We check the reported outcome on finite histories. This does not prove the
lock discipline, clock, worker termination or wakeup latency of the executable.
-/
namespace ListenerDrain

-- Independent requirement. Each entry is the retirement time of one peer
-- present at stop. Two peers may have the same time. Equality is late.
def onTime (grace : Nat) (times : List Nat) : Prop :=
  ∀ t ∈ times, t < grace

-- None is an empty slot, including a repeated cleanup. The implementation
-- keeps one sticky bit, even when the last peer leaves before the next check.
def retire (grace : Nat) (expired : Bool) : Option Nat → Bool
  | none => expired
  | some t => expired || decide (grace - t = 0)

inductive Result where
  | wait | drained | timedOut
  deriving DecidableEq

def monitor (grace now occupied : Nat) (expired : Bool) : Result :=
  if occupied = 0 then
    if expired then .timedOut else .drained
  else if grace - now = 0 then .timedOut else .wait

theorem remembers (grace : Nat) (past : List (Option Nat)) (expired : Bool) :
    past.foldl (retire grace) expired = false ↔
      expired = false ∧ onTime grace (past.filterMap id) := by
  induction past generalizing expired with
  | nil => simp [onTime]
  | cons event rest ih =>
    cases event with
    | none => simpa [retire] using ih expired
    | some t =>
      rw [List.foldl_cons, ih]
      simp [retire, onTime, Nat.sub_eq_zero_iff_le, and_assoc]

-- Cut an arbitrary history at any monitor check. Future times are a proof
-- witness only. The monitor sees just the occupied count and the sticky bit.
-- Only the forward half of monotonicity is needed: outstanding peers cannot
-- have retired earlier than this check. Nonterminal checks change no state.
theorem decision (grace now occupied : Nat)
    (past : List (Option Nat)) (future : List Nat)
    (slots : occupied = future.length)
    (clock : ∀ t ∈ future, now ≤ t) :
    let result := monitor grace now occupied (past.foldl (retire grace) false)
    let allTimes := past.filterMap id ++ future
    (result = .wait ↔ occupied ≠ 0 ∧ now < grace) ∧
    (result ≠ .wait →
      (result = .drained ↔ onTime grace allTimes) ∧
      (result = .timedOut ↔ ¬onTime grace allTimes)) := by
  subst occupied
  cases future with
  | nil =>
    have bit := remembers grace past false
    cases h : past.foldl (retire grace) false <;> simp [h] at bit <;> simp [monitor, bit]
  | cons t rest =>
    have next := clock t (by simp)
    by_cases late : grace ≤ now
    · have missed : ¬onTime grace (past.filterMap id ++ t :: rest) :=
        fun ok => Nat.not_lt_of_ge (Nat.le_trans late next) (ok t (by simp))
      simp [monitor, Nat.sub_eq_zero_of_le late, missed, Nat.not_lt_of_ge late]
    · simp [monitor, Nat.sub_eq_zero_iff_le, late, Nat.lt_of_not_ge late]

-- Two inadequate rules. Each gets a different answer from the requirement.
-- At expiry an empty acceptor is still polling. Counting workers invents work.
example : onTime 5 [] ∧ monitor 5 5 1 false = .timedOut ∧
    monitor 5 5 0 false = .drained := by
  simp [onTime, monitor]

-- The last slot retired at equality. A delayed monitor seeing just an empty
-- table misses expiry if retirement failed to set the bit.
example : ¬onTime 5 [5] ∧ monitor 5 7 0 false = .drained ∧
    monitor 5 7 0 ([some 5, none].foldl (retire 5) false) = .timedOut := by
  simp [onTime, monitor, retire]

end ListenerDrain
