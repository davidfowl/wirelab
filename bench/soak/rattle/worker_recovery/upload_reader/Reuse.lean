import Std

namespace ReaderReuse

-- Some n represents Body with n bytes collected. None covers every
-- other slot state. The socket's future bytes are not in the reader.
abbrev Input := List UInt8

def eligible (width : Nat) (body : Option Nat) : Bool :=
  match body with
  | none => false
  | some collected => decide (width ≤ collected / 2)

def park (width : Nat) (body : Option Nat) (unread : Input) : Option Input :=
  if !unread.isEmpty || eligible width body then some unread else none

theorem resume (width : Nat) (body : Option Nat) (unread tail : Input) :
    (park width body unread).getD [] ++ tail = unread ++ tail := by
  cases unread with
  | nil => simp [park]; split <;> rfl
  | cons => rfl

-- Extra readers are exactly the empty readers the old Link dropped.
theorem extra (width : Nat) (body : Option Nat) :
    park width body [] = some [] ↔ ∃ n, body = some n ∧ 2 * width ≤ n := by
  cases body <;> simp [park, eligible]
  omega

-- Each eligible link has its own body and live reservation.
theorem total (charges : List Nat) (width : Nat)
    (backed : ∀ n ∈ charges, 2 * width ≤ n) :
    2 * (width * charges.length) ≤ charges.sum := by
  induction charges with
  | nil => simp
  | cons n ns ih =>
    have one := backed n (by simp)
    have rest := ih (fun m h => backed m (by simp [h]))
    rw [List.length_cons, List.sum_cons, Nat.mul_succ]
    omega

example : park 8192 (some 16383) [] = none := by decide
example : park 8192 (some 16384) [] = some [] := by decide
example : park 8192 none [] = none := by decide
example : park 8192 none [71] = some [71] := by decide
-- Checking capacity ≤ bytes alone admits this under-backed reservation.
example : 8192 ≤ (8192 : Nat) ∧ ¬ 2 * 8192 ≤ (8192 : Nat) := by decide

end ReaderReuse
