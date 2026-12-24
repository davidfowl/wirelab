namespace RequestLineSplit

-- RFC 9112 §3, server request line after removing CRLF. This models only
-- separator placement. Method, target and version syntax are separate checks.
-- Rattle's splitn(3) leaves any further SP in the version, where the version
-- check rejects it. This is a model proof, with no compiled-code binding.
abbrev Bytes := List UInt8
abbrev sp : UInt8 := 32

def field (xs : Bytes) : Prop := xs ≠ [] ∧ sp ∉ xs

def grammar (line method target version : Bytes) : Prop :=
  field method ∧ field target ∧ field version ∧
    line = method ++ sp :: (target ++ sp :: version)

-- List.idxOf returns the input length when no SP exists.
def cut (xs : Bytes) : Option (Bytes × Bytes) :=
  let i := xs.idxOf sp
  if i < xs.length then some (xs.take i, xs.drop (i + 1)) else none

def parse (line : Bytes) : Option (Bytes × Bytes × Bytes) :=
  match cut line with
  | none => none
  | some (m, rest) =>
    match cut rest with
    | none => none
    | some (t, v) =>
      if m ≠ [] ∧ t ≠ [] ∧ v ≠ [] ∧ sp ∉ v then some (m, t, v) else none

private theorem firstSP (xs : Bytes) (found : xs.idxOf sp < xs.length) :
    sp ∉ xs.take (xs.idxOf sp) ∧
    xs = xs.take (xs.idxOf sp) ++ sp :: xs.drop (xs.idxOf sp + 1) := by
  induction xs with
  | nil => simp at found
  | cons x xs ih =>
    by_cases h : x = sp
    · subst x
      simp
    · simp only [List.idxOf_cons, beq_eq_false_iff_ne.mpr h, Bool.cond_false,
        List.length_cons, Nat.add_lt_add_iff_right] at found ⊢
      obtain ⟨absent, eq⟩ := ih found
      simp [Ne.symm h, absent, ← eq]

theorem cutExact (xs a b : Bytes) :
    cut xs = some (a, b) ↔ sp ∉ a ∧ xs = a ++ sp :: b := by
  constructor
  · intro h
    dsimp only [cut] at h
    split at h
    next found =>
      cases h
      exact firstSP xs found
    next => contradiction
  · rintro ⟨absent, rfl⟩
    have idx : (a ++ sp :: b).idxOf sp = a.length := by
      simp [List.idxOf_append, absent]
    simp [cut, idx, List.drop_append]

theorem roundTrip (m t v : Bytes) (hm : field m) (ht : field t) (hv : field v) :
    parse (m ++ sp :: (t ++ sp :: v)) = some (m, t, v) := by
  rw [parse, (cutExact _ m (t ++ sp :: v)).mpr ⟨hm.2, rfl⟩]
  simp [show cut (t ++ sp :: v) = some (t, v) from (cutExact ..).mpr ⟨ht.2, rfl⟩,
    hm.1, ht.1, hv.1, hv.2]

theorem exact (line m t v : Bytes) :
    parse line = some (m, t, v) ↔ grammar line m t v := by
  constructor
  · intro parsed
    unfold parse at parsed
    split at parsed
    · contradiction
    next a rest first =>
      split at parsed
      · contradiction
      next b c second =>
        split at parsed
        next valid =>
          cases parsed
          obtain ⟨ma, ta, va, clean⟩ := valid
          obtain ⟨mh, rfl⟩ := (cutExact ..).mp first
          obtain ⟨th, rfl⟩ := (cutExact ..).mp second
          exact ⟨⟨ma, mh⟩, ⟨ta, th⟩, ⟨va, clean⟩, rfl⟩
        next => contradiction
  · rintro ⟨hm, ht, hv, rfl⟩
    exact roundTrip m t v hm ht hv

theorem exactlyTwo {line m t v : Bytes} (ok : parse line = some (m, t, v)) :
    line.count sp = 2 := by
  obtain ⟨hm, ht, hv, rfl⟩ := (exact ..).mp ok
  simp [List.count_append, List.count_eq_zero_of_not_mem hm.2,
    List.count_eq_zero_of_not_mem ht.2, List.count_eq_zero_of_not_mem hv.2]

theorem unique {line m t v m' t' v' : Bytes}
    (a : grammar line m t v) (b : grammar line m' t' v') :
    (m, t, v) = (m', t', v') :=
  Option.some.inj (((exact ..).mpr a).symm.trans ((exact ..).mpr b))

#print axioms roundTrip
#print axioms exact
#print axioms exactlyTwo
#print axioms unique
end RequestLineSplit
