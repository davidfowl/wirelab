import SectionWire

namespace RequestOnce
open StrictLine SectionWire

-- Ordered lines, without the terminating CRLF. A generated length is
-- present even for a zero-byte POST. The request line costs no field slot.
structure Head where
  request : Bytes
  host : Bytes
  close : Bytes
  extra : List Bytes
  lengthField : Option Bytes

def Head.lines (h : Head) :=
  h.request :: h.host :: h.close :: (h.extra ++ h.lengthField.toList)

def accepts (h : Head) : Prop :=
  (∀ l ∈ h.lines, l.length ≤ 8192) ∧
  h.extra.length ≤ 98 ∧ (h.lengthField.isSome → h.extra.length < 98) ∧
  (encode h.lines).length ≤ 65536

theorem charge (ls : List Bytes) :
    (encode ls).length = (ls.map List.length).sum + 2 * ls.length + 2 := by
  induction ls with
  | nil => rfl
  | cons x xs ih =>
    simp only [encode,List.length_append,List.length_cons,List.length_nil,
               ih,List.map_cons,List.sum_cons]
    omega

theorem count (h : Head) :
    (h.extra.length ≤ 98 ∧ (h.lengthField.isSome → h.extra.length < 98)) ↔
    h.lines.length ≤ 101 := by
  unfold Head.lines
  cases h.lengthField <;> simp <;> omega

-- For every suffix, recover exactly these lines and leave every octet
-- of body and subsequent traffic untouched. No assumption about the
-- body's bytes. Does not interpret the decimal digits or parse field names.
theorem boundary (h : Head) (tail : Bytes) (ok : valid h.lines) :
    accepts h ↔
    parse decision 102 65536 (encode h.lines ++ tail) = some (h.lines,tail) := by
  rw [SectionWire.exact decision rfl 101]
  simp only [accepts,charge,Sections.fits,List.length_map,List.forall_mem_map,ok,
    true_and]
  constructor
  · rintro ⟨width,first,second,size⟩
    exact ⟨width,(count h).mp ⟨first,second⟩,size⟩
  · rintro ⟨width,n,size⟩
    obtain ⟨a,b⟩ := (count h).mpr n
    exact ⟨width,a,b,size⟩

theorem lostSlot (h : Head) (full : h.extra.length = 98)
    (present : h.lengthField.isSome) (tail : Bytes) :
    parse decision 102 65536 (encode h.lines ++ tail) ≠ some (h.lines,tail) := by
  intro parsed
  have fits := ((SectionWire.exact decision rfl 101 _ _ _ _).mp parsed).2.2
  have slots := fits.2.1
  simp only [List.length_map] at slots
  have smaller := ((count h).mpr slots).2 present
  omega

#print axioms boundary
#print axioms lostSlot
end RequestOnce
