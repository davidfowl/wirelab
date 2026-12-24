import RequestLineSplit
import RequestLineBytes
open RequestLineSplit RequestLineBytes

namespace RequestLineIL

-- The extractor checks the complete CIL template and resolves every call.
-- IndexOf returns -1 for a miss. List.idxOf uses length as the sentinel.
-- The signed bgt.s instructions require a match strictly after offset 0.
def search (x : UInt8) (xs : Bytes) : Option (Bytes × Bytes) :=
  let i := xs.idxOf x
  if 0 < i ∧ i < xs.length then some (xs.take i, xs.drop (i+1)) else none

def execute (xs : Bytes) : Option (Nat × Nat) := do
  let (m, rest) ← search first xs
  let (t, v) ← search second rest
  if v.isEmpty || v.contains extra then none else
    some (m.length, m.length + 1 + t.length)

def offsets (parts : Bytes × Bytes × Bytes) : Nat × Nat :=
  (parts.1.length, parts.1.length + 1 + parts.2.1.length)

theorem operands : first = sp ∧ second = sp ∧ extra = sp := by decide

private theorem positiveCut (xs : Bytes) :
    search sp xs = (cut xs).filter (fun p => !p.1.isEmpty) := by
  unfold search cut
  dsimp only
  by_cases found : xs.idxOf sp < xs.length
  · rw [if_pos found]
    simp [Option.filter, found, List.take_eq_nil_iff, show xs ≠ [] by
      intro h; subst xs; simp at found]
    split <;> split <;> first | rfl | omega
  · simp [found]

theorem agrees (xs : Bytes) : execute xs = (parse xs).map offsets := by
  rw [execute, operands.1, operands.2.1, operands.2.2, positiveCut]
  cases h : cut xs with
  | none => simp [parse, h]
  | some p =>
    obtain ⟨m, rest⟩ := p
    by_cases hm : m = []
    · simp [parse, h, hm, Option.filter]
      cases cut rest <;> simp
    simp only [Option.filter, List.isEmpty_eq_false_iff.mpr hm, Bool.not_false,
      ↓reduceIte, bind, Option.bind]
    rw [positiveCut]
    cases k : cut rest with
    | none => simp [parse, h, k]
    | some q =>
      obtain ⟨t, v⟩ := q
      by_cases ht : t = [] <;> by_cases hv : v = [] <;> by_cases hs : sp ∈ v <;>
        simp_all [parse, Option.filter, offsets]

-- The two offsets bound every subtraction in the caller. The full version
-- must be nonempty, so even second + 1 fits the original line length.
theorem slices {xs : Bytes} {i j : Nat} (ok : execute xs = some (i,j)) :
    0 < i ∧ i + 1 < j ∧ j + 1 < xs.length ∧
    grammar xs (xs.take i) ((xs.drop (i+1)).take (j-(i+1))) (xs.drop (j+1)) := by
  rw [agrees] at ok
  cases h : parse xs
  · simp [h] at ok
  rename_i parts
  obtain ⟨m,t,v⟩ := parts
  have eq : offsets (m,t,v) = (i,j) := by rw [h] at ok; exact Option.some.inj ok
  obtain ⟨hm,ht,hv,rfl⟩ := (exact ..).mp h
  simp only [offsets, Prod.mk.injEq] at eq
  obtain ⟨rfl,rfl⟩ := eq
  have mt := List.length_pos_iff.mpr ht.1
  have mv := List.length_pos_iff.mpr hv.1
  refine ⟨List.length_pos_iff.mpr hm.1, by omega, ?_, ?_⟩
  · simp only [List.length_append, List.length_cons]; omega
  · rw [show m.length + 1 + t.length + 1 = m.length + ((t.length + 1) + 1) by omega]
    simpa [List.drop_append, Nat.add_sub_cancel_left] using
      (show grammar (m ++ sp :: (t ++ sp :: v)) m t v from ⟨hm, ht, hv, rfl⟩)

#print axioms operands
#print axioms agrees
#print axioms slices
end RequestLineIL
