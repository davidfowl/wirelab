import EarlyHints

namespace BloodEarlyHints
open EarlyHints

-- The extractor recognizes the entry to the send_hints decision and
-- both exits. Sent and allowed are the naturals loaded from the two
-- unsigned 64-bit slots. The observed encoder return is a separate input.
structure Guard where
  equal : Bool     -- icmp eq vs ne
  invert : Bool    -- xor the encoder result with this bit

-- bb_3 branches directly to refusal on a match. Only bb_8 calls the
-- encoder. Both arms then store the refusal bit consumed by bb_11.
def reachesWrite (code : Guard) (sent allowed : Nat) (valid : Bool) : Bool :=
  if (sent == allowed) == code.equal then false else !(valid ^^ code.invert)

-- Require both the stop and the useful direction. A server that refuses
-- every hint cannot pass. Assume the caller charged a prior 100 correctly
-- and the loop has counted precisely the already flushed hints.
def Exact (code : Guard) : Prop :=
  ∀ (cap : Nat) (continued : Bool) (prior : List (List String))
    (next : List String) (q : Request) (qs : List Request) (valid : Bool),
    prior.length + continued.toNat ≤ cap →
    (reachesWrite code prior.length (cap - continued.toNat) valid = true ↔
      valid = true ∧ (run cap cap (q :: qs)
        (writes (plan continued (prior ++ [next])))).stop = .ready)

theorem characterize (code : Guard) : Exact code ↔ code.equal = true ∧ code.invert = true := by
  constructor
  · intro exact
    have test := exact 1 false [] [] ⟨0, "GET"⟩ [] true (by decide)
    rw [allowance] at test
    cases code with
    | mk a b => cases a <;> cases b <;> simp [reachesWrite] at test ⊢
  · rintro ⟨eq, inv⟩ cap continued prior next q qs valid fits
    rw [allowance]
    by_cases h : prior.length = cap - continued.toNat <;> cases valid <;> simp [reachesWrite, eq, inv, h] <;> omega

#print axioms characterize
end BloodEarlyHints
