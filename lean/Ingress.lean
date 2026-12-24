import Std

namespace Ingress
-- Counts are octets on the wire, before decoding, filtering or normalization.
-- Body bytes, extension overhead and trailers have independent allowances.
inductive Stage where
  | reading (left : Nat)
  | settled
  | failed
  deriving DecidableEq

inductive Event where
  | charge (n : Nat)
  | framingError
  | drained

def step : Stage → Event → Stage
  | .reading left, .charge n => if n ≤ left then .reading (left-n) else .failed
  | .reading _, .drained => .settled
  | .reading _, .framingError => .failed
  | q, _ => q

def applyAll (q : Stage) (events : List Event) := events.foldl step q

-- Only a valid drain event allows a subsequent message. The caller must
-- supply that event exactly at a valid delimiter and enforce Connection.
def canAdvance (q : Stage) : Bool := q == .settled

theorem failClosed (suffix : List Event) : applyAll .failed suffix = .failed := by
  induction suffix with
  | nil => rfl
  | cons e es ih => exact ih

theorem drainError (left : Nat) (suffix : List Event) :
    canAdvance (applyAll (.reading left) (.framingError :: suffix)) = false := by
  change canAdvance (applyAll .failed suffix) = false
  rw [failClosed]
  rfl

-- Declarative accounting uses a sum. The stepper only subtracts, avoiding
-- accumulation overflow in a bounded implementation.
theorem account (charges : List Nat) (cap : Nat) :
    applyAll (.reading cap) (charges.map Event.charge) =
      if charges.sum ≤ cap then .reading (cap-charges.sum) else .failed := by
  induction charges generalizing cap with
  | nil => simp [applyAll]
  | cons x xs ih =>
    change applyAll (step (.reading cap) (.charge x)) (xs.map Event.charge) = _
    simp only [step, List.sum_cons]
    split
    next h =>
      rw [ih]
      split <;> split <;> first | rfl | omega | (congr 1; omega)
    next h =>
      rw [failClosed, if_neg (by omega)]

private theorem sumAppend (xs ys : List Nat) : (xs ++ ys).sum = xs.sum + ys.sum := by
  induction xs with
  | nil => simp
  | cons _ _ ih => simp [ih,Nat.add_assoc]

theorem noReset (xs ys : List Nat) (cap : Nat)
    (over : cap < xs.sum + ys.sum) (suffix : List Event) :
    applyAll (.reading cap) (((xs ++ ys).map Event.charge) ++ suffix) = .failed := by
  unfold applyAll
  rw [List.foldl_append]
  change applyAll (applyAll (.reading cap) ((xs ++ ys).map Event.charge)) suffix = _
  rw [account,sumAppend,if_neg (by omega),failClosed]
end Ingress

#print axioms Ingress.account
#print axioms Ingress.drainError
#print axioms Ingress.noReset
