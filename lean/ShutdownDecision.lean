import Shutdown
import ShutdownAction

namespace ShutdownDecision

-- The coordinator decodes 0 as stop reading, 1 as preserve the exchange
-- and 2 as cancel both directions. Check every result the clauses allow.
theorem actions (active expired : Bool) (result : Nat) :
    shutdownSpec active expired result ↔
      (result = 0 ∧ active = false ∧ expired = false) ∨
      (result = 1 ∧ active = true ∧ expired = false) ∨
      (result = 2 ∧ expired = true) := by
  cases active <;> cases expired <;> simp [shutdownSpec]

-- These observations are the caller's obligations. No assumption that
-- a retired ID can never be reused is hidden in the selector itself.
theorem preserves {S : Type} {step : S → Shutdown.Event → S}
    {left : S → Nat} {live : S → Nat → Prop}
    (r : Shutdown.Refines step left live)
    (xs : List Shutdown.Event) (s : S) (i : Nat)
    (valid : live s i → 0 < left s)
    (active expired : Bool) (result : Nat)
    (slot : active = true ↔ live s i ∧ .retire i ∉ xs)
    (clock : expired = false ↔ (xs.map Shutdown.duration).sum < left s)
    (decision : shutdownSpec active expired result) :
    result = 1 ↔ live (xs.foldl step s) i := by
  rw [Shutdown.exact r xs s i valid, ← and_assoc, ← slot, ← clock]
  rw [actions] at decision
  rcases decision with ⟨rfl, rfl, rfl⟩ | ⟨rfl, rfl, rfl⟩ | ⟨rfl, rfl⟩ <;> simp

#print axioms actions
#print axioms preserves

end ShutdownDecision
