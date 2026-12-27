import Cycle
import QuotaBytes

namespace Quota
open QuotaBytes

-- ECMA-335 III. Numbers on the stack are unsigned 32-bit values represented
-- as naturals. Unsupported instructions and checked overflow fail closed.
def eval (arg : Nat) : List Nat → List Nat → Option Nat
  | 0x02 :: rest, s => eval arg rest (arg :: s) -- ldarg.0
  | 0x17 :: rest, s => eval arg rest (1 :: s) -- ldc.i4.1
  | 0x1f :: n :: rest, s => -- ldc.i4.s, positive subset
    if n < 128 then eval arg rest (n :: s) else none
  | 0x20 :: a :: b :: 0 :: 0 :: rest, s => -- ldc.i4, little endian, below 2^16
    if a < 256 ∧ b < 256 then eval arg rest ((a + 256 * b) :: s) else none
  | 0xfe :: 0x05 :: rest, b :: a :: s => -- clt.un
    eval arg rest ((if a < b then 1 else 0) :: s)
  | 0xd7 :: rest, b :: a :: s => -- add.ovf.un
    if a + b < 2^32 then eval arg rest ((a + b) :: s) else none
  | [0x2a], [result] => some result
  | _, _ => none

theorem atLimit : eval 1000 Admit [] = some 0 := by rfl

theorem admitted (used : Nat) :
    eval used Admit [] = some 1 ↔ used < 1000 := by
  change some (if used < 1000 then 1 else 0) = some 1 ↔ _
  split <;> simp_all

theorem reuse (used : Nat) :
    eval used AllowReuse [] = some 1 ↔ 1 < 1000 - used := by
  change some (if used < 999 then 1 else 0) = some 1 ↔ _
  split <;> simp <;> omega

theorem debit (used : Nat) (ok : eval used Admit [] = some 1) :
    eval used Debit [] = some (used + 1) ∧ used + 1 ≤ 1000 := by
  have h := (admitted used).mp ok
  change (if used + 1 < 2^32 then some (used + 1) else none) = _ ∧ _
  split <;> simp <;> omega

-- The driver models serial middleware calls with one connection-local counter.
-- Each list item represents a request eligible for dispatch before quota checks.
def run {α : Type} (used : Nat) : List α → List α
  | [] => []
  | x :: xs =>
    if eval used Admit [] = some 1 then
      match eval used Debit [] with
      | some next => x :: run next xs
      | none => []
    else []

theorem compiledDispatch {α : Type} (used : Nat) (requests : List α) :
    run used requests = Cycle.dispatch (1000 - used) requests := by
  induction requests generalizing used with
  | nil => simp [run,Cycle.orderedPrefix]
  | cons x xs ih =>
    rw [run]
    split
    next ok =>
      have h := (admitted used).mp ok
      have eq : 1000 - used = (1000 - (used + 1)) + 1 := by omega
      rw [(debit used ok).1,eq]
      simp [Cycle.dispatch,ih]
    next no =>
      rw [admitted] at no
      have eq : 1000 - used = 0 := by omega
      rw [eq,Cycle.dispatch]

theorem firstThousand {α : Type} (xs : List α) : run 0 xs = xs.take 1000 := by
  rw [compiledDispatch,Cycle.orderedPrefix]

theorem batch {α : Type} (used : Nat) (a b : List α) :
    run used (a ++ b) = run used a ++ run (used + (run used a).length) b := by
  simp only [compiledDispatch]
  rw [Cycle.dispatchSplit,Nat.sub_sub]

theorem terminal (used : Nat) :
    eval used AllowReuse [] = some 1 ↔ eval (used + 1) Admit [] = some 1 := by
  rw [reuse,admitted]
  omega

-- A server that acts on the close signal never needs a speculative
-- extra call to Admit at exhaustion. Compare with the guard-only driver.
def closeAware {α : Type} (used : Nat) : List α → List α
  | [] => []
  | x :: xs =>
    if eval used Admit [] = some 1 then
      match eval used Debit [] with
      | some next =>
        if eval used AllowReuse [] = some 1 then x :: closeAware next xs else [x]
      | none => []
    else []

theorem closeExact {α : Type} (used : Nat) (xs : List α) :
    closeAware used xs = run used xs := by
  induction xs generalizing used with
  | nil => rfl
  | cons x xs ih =>
    rw [closeAware,run]
    split
    next ok =>
      rw [(debit used ok).1]
      simp only [ih,terminal]
      split
      next => rfl
      next stop =>
        cases xs <;> simp [run,stop]
    next => rfl

theorem serialPrefix {α : Type} (xs : List α) :
    closeAware 0 xs = xs.take 1000 := by rw [closeExact,firstThousand]

end Quota
#print axioms Quota.serialPrefix
#print axioms Quota.firstThousand
#print axioms Quota.batch
#print axioms Quota.terminal
