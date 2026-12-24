import Decimal

namespace Decimal
-- A right-recursive positional definition independent of the scanner.
def positional : List Nat → Nat
  | [] => 0
  | b :: rest => (b-48) * 10^rest.length + positional rest

theorem placeValue (bs : List Nat) (initial : Nat) :
    value initial bs = initial * 10^bs.length + positional bs := by
  induction bs generalizing initial with
  | nil => simp [value,positional]
  | cons b rest ih =>
    change value (10*initial + (b-48)) rest = _
    rw [ih,List.length_cons,positional,Nat.pow_succ,Nat.add_mul]
    simp only [Nat.mul_assoc,Nat.add_assoc]
    ac_rfl

theorem exactDecimal (bs : List Nat) (n : Nat) :
    parse bs = some n ↔ bs ≠ [] ∧ (∀ b ∈ bs, valid b) ∧ positional bs = n ∧ n ≤ limit := by
  simp [parseIff,placeValue]

theorem leadingZero (bs : List Nat) (ne : bs ≠ []) :
    parse (48 :: bs) = parse bs := by
  have h (n : Nat) : parse (48 :: bs) = some n ↔ parse bs = some n := by
    simp [exactDecimal,positional,valid,ne]
  cases e : parse bs with
  | some n => exact (h n).mpr e
  | none =>
    cases f : parse (48 :: bs) with
    | none => rfl
    | some n => have := (h n).mp f; simp [e] at this

theorem countBytes (fragments : List (List Nat)) (initial : Nat) :
    fragments.foldlM scan initial = scan initial fragments.flatten := by
  induction fragments generalizing initial with
  | nil => rfl
  | cons f fs ih =>
    rw [List.foldlM_cons,List.flatten_cons,splitScan]
    cases scan initial f with
    | none => rfl
    | some k => exact ih k

end Decimal
#print axioms Decimal.exactDecimal
#print axioms Decimal.countBytes
