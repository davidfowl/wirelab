import Std
namespace PhaseClock

-- Each gap includes all time since the previous progress event in this
-- phase. Admitting an event at the deadline is already too late.
def remaining : Nat → List Nat → Option Nat
  | left, [] => some left
  | left, gap :: later =>
    if gap < left then remaining (left-gap) later else none

theorem absolute (limit : Nat) (positive : 0 < limit) (gaps : List Nat) :
    remaining limit gaps =
      if gaps.sum < limit then some (limit-gaps.sum) else none := by
  induction gaps generalizing limit with
  | nil => simp [remaining,positive]
  | cons g gs ih =>
    rw [remaining,List.sum_cons]
    by_cases h : g < limit
    · rw [if_pos h,ih _ (by omega),Nat.sub_sub]
      split <;> split <;> first | rfl | omega
    · rw [if_neg h,if_neg (by omega)]

theorem noRenewal (limit : Nat) (positive : 0 < limit) (gaps suffix : List Nat)
    (expired : limit ≤ gaps.sum) : remaining limit (gaps ++ suffix) = none := by
  have add (xs : List Nat) : (xs ++ suffix).sum = xs.sum + suffix.sum := by
    induction xs with
    | nil => simp
    | cons a as ih => simp [ih,Nat.add_assoc]
  rw [absolute _ positive,add,if_neg (by omega)]

theorem samePhase (limit : Nat) (positive : 0 < limit) (xs ys : List Nat)
    (elapsed : xs.sum = ys.sum) : remaining limit xs = remaining limit ys := by
  rw [absolute _ positive,absolute _ positive,elapsed]

-- Only the end of a complete prior request can start this next head.
-- The caller has already decided that persistence is permitted.
def nextHead (previous next : List Nat) :=
  (remaining 10000 previous).bind fun _ => remaining 10000 next

theorem persistent (previous next : List Nat) (ok : previous.sum < 10000) :
    nextHead previous next = none ↔ 10000 ≤ next.sum := by
  unfold nextHead
  rw [absolute _ (by decide) previous,if_pos ok]
  change remaining 10000 next = none ↔ _
  rw [absolute _ (by decide)]
  split <;> simp_all <;> omega

-- A successful transport return can arrive after the last byte has spent
-- all remaining time. The caller must already have checked framing, peer
-- persistence, and normal producer completion. This is only the time gate.
def finishWrite (limit : Nat) (prior : List Nat) (lastGap : Nat)
    (cancelled : Bool) : Bool :=
  match remaining limit prior with
  | none => false
  | some left => !cancelled && decide (lastGap < left)

theorem finishWrite_iff (limit : Nat) (positive : 0 < limit) (prior : List Nat)
    (lastGap : Nat) (cancelled : Bool) :
    finishWrite limit prior lastGap cancelled = true ↔
      cancelled = false ∧ prior.sum + lastGap < limit := by
  unfold finishWrite
  rw [absolute limit positive]
  by_cases before : prior.sum < limit <;> cases cancelled <;> simp [before] <;> omega

-- Checking only before the last call would permit the successor here.
theorem lateCompletion :
    remaining 10 [3, 4] = some 3 ∧
    finishWrite 10 [3, 4] 2 false = true ∧
    finishWrite 10 [3, 4] 3 false = false ∧
    finishWrite 10 [3, 4] 2 true = false := by decide

-- #101. A request body earns `unit` more time for every `rate` bytes of
-- content received. An event is a gap and the bytes it brought. Its bytes
-- count only if it came before the deadline that earlier bytes had earned.
-- The state is the time spent and the bytes received so far.
def body (limit rate unit : Nat) : Nat → Nat → List (Nat × Nat) → Option (Nat × Nat)
  | spent, received, [] => some (spent, received)
  | spent, received, (gap, bytes) :: later =>
    if spent + gap < limit + received / rate * unit
    then body limit rate unit (spent + gap) (received + bytes) later else none

theorem moreSteps {a b : Nat} (rate : Nat) (more : a ≤ b) : a / rate ≤ b / rate := by
  cases rate with
  | zero => simp
  | succ n =>
    exact (Nat.le_div_iff_mul_le (by omega)).2 (Nat.le_trans (Nat.div_mul_le_self ..) more)

-- More bytes never bring the deadline closer.
theorem bodyMonotone (limit rate unit received bytes : Nat) :
    limit + received / rate * unit ≤ limit + (received + bytes) / rate * unit :=
  Nat.add_le_add_left (Nat.mul_le_mul_right _ (moreSteps rate (by omega))) _

theorem bodyBefore (limit rate unit : Nat) (events : List (Nat × Nat)) (spent received t r : Nat)
    (live : spent < limit + received / rate * unit)
    (done : body limit rate unit spent received events = some (t, r)) :
    t < limit + r / rate * unit := by
  induction events generalizing spent received with
  | nil => simp [body] at done; obtain ⟨rfl, rfl⟩ := done; exact live
  | cons e es ih =>
    obtain ⟨gap, bytes⟩ := e
    rw [body] at done
    split at done
    case isTrue h => exact ih _ _ (Nat.lt_of_lt_of_le h (bodyMonotone ..)) done
    case isFalse => contradiction

-- However the bytes arrive, a body that is still admitted has used less
-- than the timeout plus what the body limit can earn.
theorem bodyBound (limit rate unit cap : Nat) (positive : 0 < limit) (events : List (Nat × Nat))
    (t r : Nat) (done : body limit rate unit 0 0 events = some (t, r)) (fits : r ≤ cap) :
    t < limit + cap / rate * unit :=
  Nat.lt_of_lt_of_le (bodyBefore _ _ _ _ _ _ _ _ (by omega) done)
    (Nat.add_le_add_left (Nat.mul_le_mul_right _ (moreSteps rate fits)) _)

-- A body that never reaches one step has the fixed deadline of a head,
-- however many events bring its bytes.
theorem bodyTrickle (limit rate unit : Nat) (events : List (Nat × Nat)) (spent received : Nat)
    (live : spent < limit) (few : received + (events.map (·.2)).sum < rate) :
    (body limit rate unit spent received events).isSome =
      (remaining (limit - spent) (events.map (·.1))).isSome := by
  induction events generalizing spent received with
  | nil => simp [body, remaining]
  | cons e es ih =>
    obtain ⟨gap, bytes⟩ := e
    simp only [List.map_cons, List.sum_cons] at few ⊢
    have few' : received / rate = 0 := Nat.div_eq_of_lt (by omega)
    rw [body, remaining, few']
    by_cases h : spent + gap < limit
    · rw [if_pos (by omega), if_pos (by omega), ih _ _ h (by omega), Nat.sub_sub]
    · rw [if_neg (by omega), if_neg (by omega)]; rfl

-- The same bytes at the same time earn the same in one read or in two.
theorem bodyPieces (limit rate unit spent received gap a b : Nat) (later : List (Nat × Nat)) :
    body limit rate unit spent received ((gap, a) :: (0, b) :: later) =
      body limit rate unit spent received ((gap, a + b) :: later) := by
  have more := bodyMonotone limit rate unit received a
  simp only [body, Nat.add_zero]
  by_cases h : spent + gap < limit + received / rate * unit
  · rw [if_pos h, if_pos (by omega), if_pos h, Nat.add_assoc]
  · rw [if_neg h, if_neg h]

-- A client that sends at least `rate` bytes in every `unit` always finishes.
theorem bodySteady (limit rate unit : Nat) (positive : 0 < rate) (events : List (Nat × Nat))
    (steady : ∀ e ∈ events, e.1 ≤ unit ∧ rate ≤ e.2) (spent received : Nat)
    (live : spent + unit < limit + received / rate * unit) :
    (body limit rate unit spent received events).isSome := by
  induction events generalizing spent received with
  | nil => simp [body]
  | cons e es ih =>
    obtain ⟨gap, bytes⟩ := e
    have ⟨quick, full⟩ := steady (gap, bytes) (by simp)
    simp only at quick full
    rw [body, if_pos (by omega)]
    apply ih (fun e h => steady e (by simp [h]))
    have step : received / rate + 1 ≤ (received + bytes) / rate := by
      rw [← Nat.add_div_right received positive]
      exact moreSteps rate (by omega)
    have := Nat.mul_le_mul_right unit step
    rw [Nat.add_mul] at this
    omega

-- The defaults in milliseconds. 16 MiB can hold a connection for less than
-- 286 s. One byte a second is refused at 30 s.
theorem bodyDefaults :
    30000 + 16 * 1024 * 1024 / 65536 * 1000 = 286000 ∧
    (body 30000 65536 1000 0 0 (List.replicate 29 (1000, 1))).isSome = true ∧
    body 30000 65536 1000 0 0 (List.replicate 30 (1000, 1)) = none := by decide

#print axioms bodyMonotone
#print axioms bodyBound
#print axioms bodyTrickle
#print axioms bodyPieces
#print axioms bodySteady
#print axioms bodyDefaults
#print axioms finishWrite_iff
#print axioms lateCompletion
#print axioms absolute
#print axioms noRenewal
#print axioms samePhase
#print axioms persistent
end PhaseClock
