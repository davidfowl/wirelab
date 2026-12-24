import ChunkSafety
import BudgetGateIL

namespace InterruptedUpload
open Chunks

theorem sizeAppend (wire suffix : Bytes) (acc : Option Nat) (n : Nat) (rest : Bytes)
    (ok : readSize wire acc = some (n,rest)) :
    readSize (wire ++ suffix) acc = some (n,rest ++ suffix) := by
  induction wire generalizing acc with
  | nil => simp [readSize] at ok
  | cons b bs ih =>
    by_cases cr : b = 13
    · subst b
      cases acc with
      | none => simp [readSize] at ok
      | some a =>
        cases bs with
        | nil => simp [readSize] at ok
        | cons lf tail =>
          by_cases h : lf = 10
          · subst lf
            simp [readSize] at ok
            simp [readSize,ok.1,ok.2]
          · simp [readSize,h] at ok
    · cases hex : unhex b with
      | none => simp [readSize,cr,hex] at ok
      | some d =>
        simp [readSize,cr,hex] at ok ⊢
        exact ih _ ok

theorem extend {wire data tail : Bytes} (ok : Valid wire data tail) (suffix : Bytes) :
    ∃ minFuel, ∀ f : Nat, minFuel < f →
      decode f (wire ++ suffix) = some (data,tail ++ suffix) := by
  induction ok with
  | last xs rest h =>
    refine ⟨0,?_⟩
    rintro (_|f) enough
    · omega
    rw [decode,sizeAppend _ _ _ _ _ h]; rfl
  | more xs part next remaining rest h pos later ih =>
    obtain ⟨k,recur⟩ := ih
    refine ⟨k+1,?_⟩
    rintro (_|f) enough
    · omega
    rw [decode,sizeAppend _ _ _ _ _ h]
    simp [pos,recur f (by omega)]

-- Whatever the payload, no strict cut can be mistaken for completion.
-- The decoder may be given any amount of fuel, even more than the encoder needs.
theorem interrupted (parts : List Chunk) (prefixBytes suffix : Bytes)
    (cut : prefixBytes ++ suffix = encode parts []) (missing : suffix ≠ []) (fuel : Nat) :
    decode fuel prefixBytes = none := by
  cases result : decode fuel prefixBytes with
  | none => rfl
  | some pair =>
    obtain ⟨body,tail⟩ := pair
    obtain ⟨k,more⟩ := extend (validDecode _ _ _ _ result) suffix
    have later := more (k+parts.length+1) (by omega)
    rw [cut, roundTrip _ _ _ (by omega)] at later
    have eq : tail ++ suffix = [] := (Prod.mk.inj (Option.some.inj later)).2.symm
    simp [missing] at eq

theorem permissionWithLoss (parts : List Chunk) (fuel : Nat) :
    BudgetGateIL.run false 0 [100,417] = some 1 ∧
    ∀ p q : Bytes, p ++ q = encode parts [] → q ≠ [] → decode fuel p = none := by
  exact ⟨by rfl,fun p q cut missing => interrupted parts p q cut missing fuel⟩

#print axioms sizeAppend
#print axioms extend
#print axioms interrupted
#print axioms permissionWithLoss
end InterruptedUpload
