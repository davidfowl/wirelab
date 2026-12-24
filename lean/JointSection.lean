import FieldWire
import SectionWire
import BloodIR
namespace JointSection
open StrictLine SectionWire

-- The loop is the model of section framing. Its steps are supplied by
-- the Rattle contract and extracted Blood and C# decisions respectively.
def accepted (f : Table) (slots budget : Nat) (src : Bytes)
    (lines : List Bytes) (tail : Bytes) :=
  parse f (slots+1) budget src = some (lines,tail)

theorem sectionIff (rt : Table) (contract : ∀ b a, lineSpec b.val a (rt b a))
    (slots budget : Nat) (src : Bytes) (lines : List Bytes) (tail : Bytes) :
    let spec := src = encode lines ++ tail ∧ valid lines ∧
      Sections.fits ⟨budget,slots⟩ (lines.map List.length)
    (accepted rt slots budget src lines tail ↔ spec) ∧
    (accepted BloodIR.line slots budget src lines tail ↔ spec) ∧
    (accepted StrictLineIL.compiled slots budget src lines tail ↔ spec) := by
  have r : rt = decision := by
    funext b a
    exact (LineBridge.unique b a _).mp (contract b a)
  have b : BloodIR.line = decision := by
    funext v a
    simp [BloodIR.line,BloodIR.byte]
  have c : StrictLineIL.compiled = decision := by
    funext v a
    simp [StrictLineIL.compiled,StrictLineIL.lookup]
  exact ⟨SectionWire.exact _ r _ _ _ _ _, SectionWire.exact _ b _ _ _ _ _,
    SectionWire.exact _ c _ _ _ _ _⟩

theorem roundTrip (rt : Table) (contract : ∀ b a, lineSpec b.val a (rt b a))
    (slots budget : Nat) (lines : List Bytes) (tail : Bytes)
    (ok : valid lines) (fit : Sections.fits ⟨budget,slots⟩ (lines.map List.length)) :
    let src := encode lines ++ tail
    accepted rt slots budget src lines tail ∧
    accepted BloodIR.line slots budget src lines tail ∧
    accepted StrictLineIL.compiled slots budget src lines tail := by
  obtain ⟨r,b,c⟩ := sectionIff rt contract slots budget (encode lines ++ tail) lines tail
  exact ⟨r.mpr ⟨rfl,ok,fit⟩, b.mpr ⟨rfl,ok,fit⟩, c.mpr ⟨rfl,ok,fit⟩⟩

#print axioms sectionIff
#print axioms roundTrip

theorem fields (rt : Table) (contract : ∀ b a, lineSpec b.val a (rt b a))
    (slots budget : Nat) (src : Bytes) (ps : List FieldWire.Field) (tail : Bytes) :
    let spec := FieldWire.spec slots budget src ps tail
    (FieldWire.read rt slots budget src = some (ps,tail) ↔ spec) ∧
    (FieldWire.read BloodIR.line slots budget src = some (ps,tail) ↔ spec) ∧
    (FieldWire.read StrictLineIL.compiled slots budget src = some (ps,tail) ↔ spec) := by
  have r : rt = decision := by
    funext b a
    exact (LineBridge.unique b a _).mp (contract b a)
  have b : BloodIR.line = decision := by
    funext v a
    simp [BloodIR.line,BloodIR.byte]
  have c : StrictLineIL.compiled = decision := by
    funext v a
    simp [StrictLineIL.compiled,StrictLineIL.lookup]
  exact ⟨FieldWire.exact _ r _ _ _ _ _, FieldWire.exact _ b _ _ _ _ _,
    FieldWire.exact _ c _ _ _ _ _⟩

#print axioms fields
end JointSection
