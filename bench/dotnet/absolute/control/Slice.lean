import Std

namespace Slice
variable {α : Type} (query : α → Bool)

-- One element per code unit, query true exactly on '?'. Assume validation
-- succeeds and both versions select the same valid offset. Model content,
-- not object identity, allocation or the authority and component validators.
def original (raw : List α) (offset : Nat) : List α :=
  (raw.drop offset).takeWhile (fun c => !query c)

-- findIdx returns the suffix length when IndexOf would return -1.
-- Substring(offset, count) covers [offset, offset + count) in the target.
def whole (raw : List α) (offset : Nat) : List α :=
  let count := (raw.drop offset).findIdx query
  (raw.take (offset + count)).drop offset

theorem first (xs : List α) :
    xs.take (xs.findIdx query) = xs.takeWhile (fun c => !query c) := by
  induction xs with
  | nil => rfl
  | cons c rest ih =>
    cases h : query c <;> simp [List.findIdx_cons, List.takeWhile_cons, h, ih]

theorem equivalent (raw : List α) (offset : Nat) (valid : offset ≤ raw.length) :
    offset + (raw.drop offset).findIdx query ≤ raw.length ∧
    whole query raw offset = original query raw offset := by
  constructor
  · have bound := List.findIdx_le_length (p := query) (xs := raw.drop offset)
    rw [List.length_drop] at bound
    omega
  · unfold whole original
    exact List.take_drop.symm.trans (first query (raw.drop offset))

theorem missing (raw : List α) (offset : Nat)
    (none : ∀ c ∈ raw.drop offset, query c = false) :
    whole query raw offset = raw.drop offset := by
  simp only [whole, ← List.take_drop, List.findIdx_eq_length.mpr none, List.take_length]

def path (slash : α) (xs : List α) := if xs.isEmpty then [slash] else xs

theorem normalized (raw : List α) (offset : Nat) (valid : offset ≤ raw.length) (slash : α) :
    path slash (whole query raw offset) = path slash (original query raw offset) := by
  rw [(equivalent query raw offset valid).2]

-- No suffix and a query-only suffix both select the default path.
theorem empty (raw : List α) (slash : α) :
    path slash (whole query raw raw.length) = [slash] := by
  simp [whole, path]

theorem queryOnly (raw : List α) (offset : Nat) (mark slash : α) (rest : List α)
    (suffix : raw.drop offset = mark :: rest) (hit : query mark = true) :
    path slash (whole query raw offset) = [slash] := by
  simp [whole, suffix, List.findIdx_cons, hit, path]

#print axioms equivalent
#print axioms missing
#print axioms normalized
#print axioms empty
#print axioms queryOnly
end Slice
