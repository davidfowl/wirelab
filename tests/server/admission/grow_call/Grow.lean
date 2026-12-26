import BodyStorageIL
import DecodeGrow

namespace Grow
open BodyStorage

-- Model only the normalized caller through the private-path ret. The extractor
-- resolves members and checks the rental suffix. Assume ordinary single-owner
-- field reads, valid Int32 lengths and no fault inside a called method.
inductive Exit where
  | alreadyOwned
  | materialize (capacity : Nat)
  | rent
  deriving DecidableEq

local instance (k n d : Nat) : Decidable (BodyStorageIL.accepts k n d) := by
  unfold BodyStorageIL.accepts
  split <;> try split
  all_goals infer_instance

local instance (n d : Nat) : Decidable (MayOwn 8192 n d) := by
  unfold MayOwn
  infer_instance

-- ldarg.1 supplies declared to call 5 and again to call 6 on this.
-- brfalse.s skips all eight bytes through ret, reaching offset 49 in stock.
def run (delta k count declared : Nat) (pooled : Bool) : Exit :=
  if count = 0 ∨ pooled = true then
    if BodyStorageIL.accepts k (count + delta) declared then .materialize declared else .rent
  else .alreadyOwned

def policy (count declared : Nat) (pooled : Bool) : Exit :=
  if count ≠ 0 ∧ pooled = false then .alreadyOwned
  else if MayOwn 8192 count declared then .materialize declared else .rent

theorem refines :
    ∃ delta k, decode GrowBytes.original = some delta ∧
      BodyStorageIL.decode StorageBytes.original = some k ∧
      ∀ count declared pooled, count ≤ 16777216 → declared ≤ 16777216 →
        k * (count + delta) ≤ 2147483647 ∧
        run delta k count declared pooled = policy count declared pooled := by
  obtain ⟨k, helper, ok⟩ := BodyStorageIL.refines
  refine ⟨0, k, by decide, helper, ?_⟩
  intro count declared pooled hc hd
  obtain ⟨safe, agree⟩ := ok count declared hc hd
  refine ⟨safe, ?_⟩
  cases pooled <;> simp [run, policy, agree]

-- Same helper bytes. Counting the incoming byte before it is staged allows
-- a private allocation at 8192 received and 16385 declared.
theorem control :
    decode (GrowBytes.original.take 33 ++ [0x17, 0x58] ++ GrowBytes.original.drop 33) = some 1 ∧
    BodyStorageIL.decode StorageBytes.original = some 2 ∧
    run 1 2 8192 16385 true = .materialize 16385 ∧ policy 8192 16385 true = .rent := by
  decide

#print axioms refines
#print axioms control
end Grow
