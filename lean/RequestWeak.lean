import Std
import Full
import Weak

namespace RequestWeak

-- Sender counts the two fixed fields independently of representation length.
def admitted (extra : Nat) (hasLength : Bool) :=
  if extra + 2 + hasLength.toNat ≤ 100 then 1 else 0

theorem strong (n r : Nat) (b : Bool) : fullSpec n b r ↔ r = admitted n b := by
  cases b <;> simp [fullSpec,admitted,Bool.toNat] <;> split <;> omega

-- Even restricting the return value to a bit, exactly one input admits
-- both outcomes after deleting the clause. The new body picks the wrong one.
theorem gap (n r : Nat) (b : Bool) :
    weakSpec n b r ↔ (n = 98 ∧ b = true) ∨ r = admitted n b := by
  cases b <;> simp [weakSpec,admitted,Bool.toNat] <;> split <;> omega

theorem twoAnswers : weakSpec 98 true 0 ∧ weakSpec 98 true 1 ∧ ¬ fullSpec 98 true 1 := by
  rw [gap,gap,strong]
  decide

theorem badSender (n : Nat) (b : Bool) :
    weakSpec n b (if n ≤ 98 then 1 else 0) := by
  rw [gap]
  cases b <;> simp [admitted,Bool.toNat] <;> (repeat' split) <;> simp_all <;> omega

#print axioms strong
#print axioms gap
#print axioms twoAnswers
#print axioms badSender
end RequestWeak
