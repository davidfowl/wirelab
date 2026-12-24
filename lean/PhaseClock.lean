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

#print axioms finishWrite_iff
#print axioms lateCompletion
#print axioms absolute
#print axioms noRenewal
#print axioms samePhase
#print axioms persistent
end PhaseClock
