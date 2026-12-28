import Quota

namespace ExchangeStep
open Quota QuotaBytes

-- Compare normal exits only. Trust the caller to pass the admitted counter,
-- the same branch decision and one debit on every path back to the loop.
-- A terminal exit can occur before or after debit. Its count is unobservable.
def stock (used : Nat) (stop : Bool) : Option Nat :=
  if stop then none else some (used + 1)

def step (used : Nat) (stop : Bool) : Nat :=
  if stop then 0 else (eval used Debit []).getD 0

def decode (result : Nat) : Option Nat :=
  if result = 0 then none else some result

theorem sameExit (used : Nat) (stop : Bool) (ok : eval used Admit [] = some 1) :
    decode (step used stop) = stock used stop := by
  cases stop <;> simp [decode, step, stock, (debit used ok).1]

-- Each item is an otherwise reusable exchange. Quota alone decides closure
-- here. The final exchange is served even if it returns the stop sentinel.
def serve {α : Type} (used : Nat) : List α → List α
  | [] => []
  | x :: xs =>
    if eval used Admit [] = some 1 then
      match decode (step used (eval used AllowReuse [] != some 1)) with
      | none => [x]
      | some next => x :: serve next xs
    else []

theorem samePrefix {α : Type} (used : Nat) (xs : List α) :
    serve used xs = closeAware used xs := by
  induction xs generalizing used with
  | nil => rfl
  | cons x xs ih =>
    rw [serve, closeAware]
    split
    next ok =>
      rw [sameExit _ _ ok, (debit used ok).1]
      by_cases h : eval used AllowReuse [] = some 1 <;> simp [stock, h, ih]
    next => rfl

theorem fromZero {α : Type} (xs : List α) :
    serve 0 xs = xs.take 1000 := by rw [samePrefix, serialPrefix]

-- Returning the incoming counter on success loses the first continuation.
def preDebit (used : Nat) (stop : Bool) : Nat := if stop then 0 else used

theorem preDebitCollision :
    eval 0 Admit [] = some 1 ∧ eval 0 AllowReuse [] = some 1 ∧
    preDebit 0 false = step 0 true ∧ decode (preDebit 0 false) ≠ stock 0 false := by decide

end ExchangeStep
#print axioms ExchangeStep.sameExit
#print axioms ExchangeStep.fromZero
#print axioms ExchangeStep.preDebitCollision
