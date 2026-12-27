import Std

namespace Neighbor

-- RFC 9110 §§5.1–5.3. Model one captured, nonprojected request section.
-- Assume accepted ASCII field names, correct ProtocolName classification
-- and an unchanged value path (the value here is already parsed). The
-- reference uses character lowercase, independent of the byte comparison.
abbrev Bytes := List UInt8
structure Field where
  name : Bytes
  value : Bytes
  protocol : Bool

def lower (b : UInt8) := UInt8.ofNat (Char.ofNat b.toNat).toLower.toNat
def reference (f : Field) := (f.name.map lower, f.value)

-- As in lean/FieldValue.lean, assume ProtocolName and FieldName return
-- the folded spelling and Ascii.EqualsIgnoreCase compares entire names.
-- This models contents, not C# object identity, storage or the runtime.
def foldByte (b : UInt8) : UInt8 :=
  if 65 ≤ b ∧ b ≤ 90 then b + 32 else b

def matchesName (a b : Bytes) := a.map foldByte == b.map foldByte

def choose (test : Bytes → Bytes → Bool) (prior : Option Bytes) (f : Field) : Bytes :=
  match prior with
  | some last => if !f.protocol && test f.name last then last else f.name.map foldByte
  | none => f.name.map foldByte

def capture (test : Bytes → Bytes → Bool) (prior : Option Bytes) :
    List Field → List (Bytes × Bytes)
  | [] => []
  | f :: fs =>
    let name := choose test prior f
    (name, f.value) :: capture test (some name) fs

set_option maxRecDepth 2048 in
set_option maxHeartbeats 1000000 in
private theorem alphabet : ∀ i : Fin 128,
    let b := UInt8.ofNat i.val
    foldByte b = lower b ∧ foldByte (lower b) = lower b := by decide

theorem ordered (fs : List Field) (ascii : ∀ f ∈ fs, ∀ b ∈ f.name, b.toNat < 128)
    (prior : Option Bytes) (canonical : ∀ p ∈ prior, p.map foldByte = p) :
    capture matchesName prior fs = fs.map reference := by
  induction fs generalizing prior with
  | nil => rfl
  | cons f fs ih =>
    have letter (b : UInt8) (h : b ∈ f.name) :
        foldByte b = lower b ∧ foldByte (lower b) = lower b := by
      simpa using alphabet ⟨b.toNat, ascii f (by simp) b h⟩
    have same : f.name.map foldByte = f.name.map lower :=
      List.map_congr_left fun b h => (letter b h).1
    have next : (f.name.map lower).map foldByte = f.name.map lower := by
      rw [List.map_map]
      exact List.map_congr_left fun b h => (letter b h).2
    have key : choose matchesName prior f = f.name.map lower := by
      cases prior with
      | none => exact same
      | some p =>
        simp only [choose, matchesName, canonical p (by simp), same]
        split
        · rename_i hit
          exact (eq_of_beq (Bool.and_eq_true_iff.mp hit).2).symm
        · rfl
    simp only [capture, key, List.map_cons, reference]
    rw [ih (fun g h => ascii g (by simp [h])) _ (by simpa using next)]

-- Equal lengths alone would silently turn X-B into another X-A.
private def sample : List Field :=
  [⟨[88,45,65], [65], false⟩, ⟨[120,45,97], [66], false⟩, ⟨[88,45,66], [67], false⟩]

example : capture matchesName none sample = sample.map reference := by decide
example : capture (fun a b => a.length == b.length) none sample ≠ sample.map reference := by decide

end Neighbor
