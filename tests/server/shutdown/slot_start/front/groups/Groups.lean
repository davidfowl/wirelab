import Std

namespace LaunchGroups

-- #234. The candidate uses width 8. Natural arithmetic assumes the C#
-- array size calculation fits. Each list entry is one independent signal,
-- not a guarantee that the scheduler has run its waiting workers.
def count (n width : Nat) := (n + width - 1) / width

def decision (signals width i : Nat) (start : Bool) : Option Bool :=
  (List.replicate signals start)[i / width]?

variable {n width i g : Nat}

theorem covered (hw : 0 < width) (hi : i < n) :
    i / width < count n width := by
  unfold count
  rw [← Nat.add_one_le_iff, Nat.le_div_iff_mul_le hw, Nat.add_mul, Nat.one_mul]
  have := Nat.div_mul_le_self i width
  omega

theorem used (hw : 0 < width) (hg : g < count n width) :
    ∃ i, i < n ∧ i / width = g := by
  refine ⟨g * width, ?_, Nat.mul_div_cancel g hw⟩
  unfold count at hg
  rw [← Nat.add_one_le_iff, Nat.le_div_iff_mul_le hw, Nat.add_mul, Nat.one_mul] at hg
  omega

theorem published (hw : 0 < width) (hi : i < n) (start : Bool) :
    decision (count n width) width i start = some start :=
  List.getElem?_replicate_of_lt (covered hw hi)

-- A failed registration can leave a prefix ending partway through a group.
theorem rollback {registered : Nat} (hw : 0 < width)
    (bound : registered ≤ n) (hi : i < registered) :
    decision (count n width) width i false = some false :=
  published hw (Nat.lt_of_lt_of_le hi bound) false

-- With all workers registered, skipping the last signal strands at least
-- one worker on either decision, including a one-worker launch.
theorem skipLast (hw : 0 < width) (hn : 0 < n) (start : Bool) :
    ∃ i, i < n ∧ decision (count n width - 1) width i start = none := by
  have positive : 0 < count n width := by simpa using covered hw hn
  have last : count n width - 1 < count n width := by omega
  obtain ⟨j, hj, group⟩ := used hw last
  exact ⟨j, hj, by simp [decision, List.getElem?_replicate, group]⟩

end LaunchGroups
