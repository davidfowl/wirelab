import Std

namespace Residual

-- Independent admission rule in bytes. Assume no unrelated charges, each
-- completed probe fully released, and 100/503 determined solely by this rule.
-- The observations do not establish what happened between probes.
def Fits (capacity held demand : Nat) : Prop := held + demand ≤ capacity

-- At zero residual the lower bound is the existing grant, not a zero-byte POST.
theorem adjacent (capacity held n : Nat) :
    Fits capacity held n ∧ ¬ Fits capacity held (n + 1) ↔ held + n = capacity := by
  unfold Fits
  omega

theorem probes (capacity held : Nat) (grant : held ≤ capacity) :
    (¬ Fits capacity held 1 ↔ held = capacity) ∧
    (Fits capacity held 1 ∧ ¬ Fits capacity held 2 ↔ held + 1 = capacity) := by
  unfold Fits
  omega

-- The same three decoded bytes cost three for fixed length or four for
-- chunked framing while output is pending. An early refund mimics fixed.
theorem threeDecoded :
    (Fits 4 3 1 ∧ ¬ Fits 4 3 2) ∧ (¬ Fits 4 4 1 ∧ ¬ Fits 4 4 2) ∧
    (Fits 4 (4 - 1) 1 ∧ ¬ Fits 4 (4 - 1) 2) := by
  unfold Fits
  omega

-- After EOF, hold a fresh full-size grant while trying one more byte.
-- The observed balance may exceed the configured limit in a faulty writer.
theorem restored (limit balance : Nat) :
    Fits balance 0 limit ∧ ¬ Fits balance limit 1 ↔ balance = limit := by
  unfold Fits
  omega

-- Returning only the outstanding part hides an early refund at EOF.
-- Returning the original charge a second time for those spare bytes does not.
theorem doubleRefund (limit charge spare : Nat)
    (granted : charge ≤ limit) (valid : spare ≤ charge) (positive : 0 < spare) :
    let free := limit - charge + spare
    free + (charge - spare) = limit ∧
    Fits (free + charge) 0 limit ∧ Fits (free + charge) limit 1 := by
  unfold Fits
  omega

#print axioms adjacent
#print axioms probes
#print axioms threeDecoded
#print axioms restored
#print axioms doubleRefund
end Residual
