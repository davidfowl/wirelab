import Std

namespace FieldValue
abbrev Bytes := List UInt8

-- RFC 9110 §§5.1 and 5.5. Only names are case insensitive. OWS is
-- SP or HTAB. Commas, colons and whitespace inside a value stay intact.
def lower (b : UInt8) : UInt8 := UInt8.ofNat (Char.ofNat b.toNat).toLower.toNat
def ows (b : UInt8) : Bool := b == 32 || b == 9
def trim (v : Bytes) : Bytes := ((v.dropWhile ows).reverse.dropWhile ows).reverse
def normalize (p : Bytes × Bytes) := (p.1.map lower, trim p.2)

theorem skip (pad v : Bytes) (ok : ∀ b ∈ pad, ows b = true) :
    (pad ++ v).dropWhile ows = v.dropWhile ows := by
  induction pad with
  | nil => rfl
  | cons b bs ih =>
    simp only [List.forall_mem_cons] at ok
    simp [List.dropWhile, ok.1, ih ok.2]

-- After dropping leading OWS either the entire value disappears or
-- the first surviving byte stops the scan before any trailing padding.
theorem trailing (v pad : Bytes) (ok : ∀ b ∈ pad, ows b = true) :
    (v ++ pad).dropWhile ows = v.dropWhile ows ∨
    (v ++ pad).dropWhile ows = v.dropWhile ows ++ pad := by
  induction v with
  | nil => exact Or.inl (by simpa using skip pad [] ok)
  | cons b bs ih =>
    by_cases h : ows b = true
    · simpa [List.dropWhile, h] using ih
    · exact Or.inr (by simp [List.dropWhile, h])

theorem padding (left v right : Bytes)
    (l : ∀ b ∈ left, ows b = true) (r : ∀ b ∈ right, ows b = true) :
    trim (left ++ v ++ right) = trim v := by
  unfold trim
  rw [List.append_assoc, skip _ _ l]
  rcases trailing v right r with h | h
  · rw [h]
  · rw [h, List.reverse_append, skip _ _ (by simpa using r)]

-- A single interior tab survives. Deleting all OWS would pass padding.
theorem interior (x y : UInt8) (hx : ows x = false) (hy : ows y = false) :
    trim [x, 9, y] = [x, 9, y] := by
  simp [trim, List.dropWhile, hx, hy]

#print axioms padding
#print axioms interior
end FieldValue
