import Std

namespace StreamLength

-- The adapter supplies one successful-segment transition. None forbids
-- this write. Transport failure and producer abort are separate outcomes.
abbrev Debit := Nat → Nat → Option Nat

def Refines (step : Debit) : Prop :=
  ∀ left n, step left n = if n ≤ left then some (left - n) else none

def run (step : Debit) : Nat → List Nat → Option Nat
  | left, [] => some left
  | left, n :: ns => (step left n).bind fun rest => run step rest ns

-- The oracle depends only on the total, independently of how writes are split.
theorem accounting {step : Debit} (h : Refines step) (ns : List Nat) (size : Nat) :
    run step size ns = if ns.sum ≤ size then some (size - ns.sum) else none := by
  induction ns generalizing size with
  | nil => simp [run]
  | cons n ns ih =>
    rw [run, h, List.sum_cons]
    split
    · simp only [Option.bind, ih]
      split <;> split <;> first | rfl | omega | (congr 1; omega)
    · simp only [Option.bind]
      split <;> first | rfl | omega

theorem exact {step : Debit} (h : Refines step) (ns : List Nat) (size : Nat) :
    run step size ns = some 0 ↔ ns.sum = size := by
  rw [accounting h]
  split <;> simp <;> omega

theorem segmented {step : Debit} (h : Refines step) (xs ys : List Nat)
    (same : xs.sum = ys.sum) (size : Nat) :
    run step size xs = run step size ys := by
  rw [accounting h, accounting h, same]

-- A policy allowing any non-overflowing prefix also allows a short body.
example : ∃ size : Nat, ∃ writes : List Nat, writes.sum ≤ size ∧ writes.sum ≠ size :=
  ⟨3, [1, 1], by decide⟩

#print axioms accounting
#print axioms exact
#print axioms segmented
end StreamLength
