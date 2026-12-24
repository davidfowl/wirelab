import Positional
import DigitBytes

namespace Digit
-- Byte argument is zero-extended. ECMA-335 sub wraps at 32 bits.
def eval (arg : Nat) : List Nat → List Nat → Option Nat
  | 0x02 :: ops, s => eval arg ops (arg :: s)
  | 0x1f :: k :: ops, s => if k < 128 then eval arg ops (k :: s) else none
  | 0x59 :: ops, b :: a :: s =>
    eval arg ops (((a + 2^32 - b) % 2^32) :: s)
  | 0xfe :: 0x05 :: ops, b :: a :: s =>
    eval arg ops ((if a < b then 1 else 0) :: s)
  | [0x2a], [v] => some v
  | _, _ => none

theorem excludesColon : eval 58 digitCode [] = some 0 := by rfl

theorem isDigit (b : Nat) (byte : b < 256) :
    eval b digitCode [] = some 1 ↔ Decimal.valid b := by
  change some (if (b + 4294967296 - 48) % 4294967296 < 10 then 1 else 0) = some 1 ↔ _
  unfold Decimal.valid
  split <;> simp <;> omega

-- Drop only redundant ASCII zeroes. Preserve the final zero.
def strip : List Nat → List Nat
  | 48 :: x :: xs => strip (x :: xs)
  | xs => xs

theorem preserve (xs : List Nat) : Decimal.parse (strip xs) = Decimal.parse xs := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    by_cases h : x = 48
    · subst x
      cases xs with
      | nil => rfl
      | cons y ys =>
        rw [Decimal.leadingZero _ (by simp)]
        exact ih
    · simp [strip,h]

def gate (xs : List Nat) : Bool :=
  !xs.isEmpty && xs.length ≤ 19 && xs.all (fun b => eval b digitCode [] == some 1)

theorem gateIff (xs : List Nat) (bytes : ∀ b ∈ xs, b < 256) :
    gate xs = true ↔ xs ≠ [] ∧ xs.length ≤ 19 ∧ ∀ b ∈ xs, Decimal.valid b := by
  simp only [gate,Bool.and_eq_true,List.all_eq_true,beq_iff_eq]
  simp [and_assoc]
  intro _ _
  exact forall_congr' (fun b => forall_congr' (fun mem => isDigit b (bytes b mem)))

theorem noSign (s : Nat) (xs : List Nat) (sign : s = 43 ∨ s = 45) :
    gate (strip (s :: xs)) = false := by
  have fail : eval s digitCode [] ≠ some 1 := by
    rw [ne_eq,isDigit s (by omega)]
    unfold Decimal.valid
    omega
  have h : s ≠ 48 := by omega
  simp [strip,h,gate,fail]
end Digit
#print axioms Digit.isDigit
#print axioms Digit.gateIff
#print axioms Digit.noSign

namespace Digit
theorem stripMem (xs : List Nat) (b : Nat) (mem : b ∈ strip xs) : b ∈ xs := by
  induction xs with
  | nil => exact mem
  | cons x xs ih =>
    by_cases h : x = 48
    · subst x
      cases xs with
      | nil => exact mem
      | cons y ys => exact List.mem_cons_of_mem _ (ih mem)
    · simpa [strip,h] using mem

theorem compact (xs : List Nat) :
    ∀ y ys, strip xs = y :: ys → ys ≠ [] → y ≠ 48 := by
  induction xs with
  | nil => simp [strip]
  | cons x xs ih =>
    by_cases h : x = 48
    · subst x
      cases xs with
      | nil => simp [strip]
      | cons y ys => exact ih
    · simp [strip,h]

theorem enoughSpace (xs : List Nat) (n : Nat) (ok : Decimal.parse xs = some n) :
    (strip xs).length ≤ 19 := by
  rw [← preserve xs,Decimal.exactDecimal] at ok
  cases eq : strip xs with
  | nil => simp
  | cons y ys =>
    rw [eq] at ok
    obtain ⟨_,digits,rfl,bound⟩ := ok
    by_cases empty : ys = []
    · simp [empty]
    have nz := compact xs y ys eq empty
    have low := digits y (by simp)
    unfold Decimal.valid at low
    simp only [Decimal.positional,Decimal.limit] at bound
    by_cases large : (y :: ys).length ≤ 19
    · exact large
    have exp : 8 ≤ ys.length := by simp only [List.length_cons] at large; omega
    have p := Nat.pow_le_pow_right (show 0 < 10 by decide) exp
    have m := Nat.mul_le_mul_right (10^ys.length) (show 1 ≤ y-48 by omega)
    simp only [Nat.one_mul] at m
    omega

-- For a byte field destined for the bounded body parser, prechecking the
-- compacted numeral and then parsing it cannot change the result.
def checked (xs : List Nat) := if gate (strip xs) then Decimal.parse (strip xs) else none

theorem transparent (xs : List Nat) (bytes : ∀ b ∈ xs, b < 256) :
    checked xs = Decimal.parse xs := by
  unfold checked
  rw [preserve]
  cases e : Decimal.parse xs with
  | none => simp
  | some n =>
    have ok := (Decimal.exactDecimal (strip xs) n).mp ((preserve xs).trans e)
    have g := (gateIff (strip xs) (fun b h => bytes b (stripMem xs b h))).mpr
      ⟨ok.1,enoughSpace xs n e,ok.2.1⟩
    simp [g]
end Digit
#print axioms Digit.transparent
