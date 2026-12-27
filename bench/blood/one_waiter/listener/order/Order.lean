import Std

namespace IdleOrder

-- A fixed snapshot of the initial eligible quiet owners. The scan visits
-- places in ascending order and replaces the winner only on an earlier stamp.
abbrev Key := Nat × Nat  -- idle timestamp, place

def earlier (x y : Key) : Bool :=
  decide (x.1 < y.1 ∨ (x.1 = y.1 ∧ x.2 < y.2))

def separates (first last : List Key) : Prop :=
  ∀ x ∈ first, ∀ y ∈ last, earlier x y = true

-- Two equally sized cuts of the same owners cannot both separate the
-- older from the younger while leaving an older owner on the other side.
private theorem included {a b c d : List Key}
    (cover : (a ++ b).Perm (c ++ d)) (size : a.length = c.length)
    (ab : separates a b) (cd : separates c d) : a ⊆ c := by
  intro x hx
  apply Classical.byContradiction
  intro missing
  have xd := (List.mem_append.mp (cover.subset (List.mem_append.mpr (.inl hx)))).resolve_left missing
  have allC : c.filter a.contains = c := by
    apply List.filter_eq_self.mpr
    intro y hy
    apply List.contains_iff_mem.mpr
    rcases List.mem_append.mp (cover.symm.subset (List.mem_append.mpr (.inl hy))) with ya | yb
    · exact ya
    · have xy := ab x hx y yb
      have yx := cd y hy x xd
      simp [earlier] at xy yx
      omega
  have noB : b.filter a.contains = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro y hy member
    simpa [earlier] using ab y (List.contains_iff_mem.mp member) y hy
  have count := (cover.filter a.contains).length_eq
  have extra := List.length_pos_of_mem (List.mem_filter.mpr ⟨xd, List.contains_iff_mem.mpr hx⟩)
  rw [List.filter_append, noB, List.append_nil, List.filter_append, allC, List.length_append] at count
  have := List.length_filter_le a.contains a
  omega

-- The client list is split at the number selected. Compare membership,
-- allowing the two lists to differ in order within either part.
theorem prefixAgreement {selected left front back : List Key}
    (cover : (selected ++ left).Perm (front ++ back)) (size : selected.length = front.length)
    (distinct : (front ++ back).Nodup) (oldest : separates selected left) :
    (∀ x, x ∈ selected ↔ x ∈ front) ↔ separates front back := by
  constructor
  · intro same x hx y hy
    apply oldest x ((same x).mpr hx) y
    rcases List.mem_append.mp (cover.symm.subset (List.mem_append.mpr (.inr hy))) with h | h
    · exact False.elim ((List.pairwise_append.mp distinct).2.2 y ((same y).mp h) y hy rfl)
    · exact h
  · intro split x
    exact ⟨fun h => included cover size oldest split h,
           fun h => included cover.symm size.symm split oldest h⟩

-- The first client got its reply before the second but became idle later.
theorem differentPrefix :
    let receipts : List Key := [(12, 0), (10, 1)]
    (receipts.mergeSort earlier).take 1 ≠ receipts.take 1 := by simp [List.mergeSort, earlier]

-- With equal stamps the lower place wins, even if its client was second.
#guard ([(10, 1), (10, 0)] : List Key).mergeSort earlier == [(10, 0), (10, 1)]

end IdleOrder
