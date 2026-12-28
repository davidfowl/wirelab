import Std

namespace WriterReuse

-- Nanoseconds since the first scheduled probe. The driver issues only one
-- request at a time on this connection. Even an instantaneous catch-up
-- cannot make any later reply complete before the first one.
def due (i : Nat) := i * 1000000000 / 1024

theorem allLate (first : Nat) (finished : Fin 999 → Nat)
    (ordered : ∀ i, first ≤ finished i)
    (stall : due 998 + 1000000000 < first) :
    ∀ i : Fin 999, 1000000000 < finished i - due i.val := by
  intro i
  have bound : due i.val ≤ due 998 :=
    by unfold due; omega
  have h := ordered i
  omega

-- Strict inequality matters. Finishing at the last deadline is on time.
example : due 998 + 1000000000 = 1974609375 := by decide
example : ¬ (1000000000 < 1974609375 - due 998) := by decide

#print axioms allLate
end WriterReuse
