import Std

namespace Seen

-- #257. IDs are stable within one listener lifetime. Each wave records
-- whether a worker observed traffic, a probe, both or neither. We assume
-- the snapshots are accurate. This model says nothing about memory use.
abbrev Mask (n : Nat) := Fin n → Bool

structure Wave (n : Nat) where
  traffic : Mask n
  probes : Mask n

variable {n : Nat}

def count (m : Mask n) := (List.finRange n).countP m
def unionOf (a b : Mask n) : Mask n := fun i => a i || b i
def newIds (prior next : Mask n) : Mask n := fun i => !prior i && next i
def seen (waves : List (Wave n)) : Mask n :=
  fun i => waves.any fun w => w.traffic i || w.probes i

-- visits.patch scans cumulative counters in worker index order.
-- For either category, a positive counter marks exactly a prior visit
-- or a positive increment. No common timestamp across IDs is needed.
def positive (c : Fin n → Nat) : Mask n := fun i => decide (0 < c i)

theorem snapshotStep (prev curr : Fin n → Nat) (ordered : ∀ i, prev i ≤ curr i) :
    positive curr = unionOf (positive prev) (positive (fun i => curr i - prev i)) := by
  funext i
  have := ordered i
  apply Bool.eq_iff_iff.mpr
  simp only [unionOf, positive, Bool.or_eq_true, decide_eq_true_eq]
  omega

theorem splitCount (a b : Mask n) :
    count (unionOf a b) = count a + count (newIds a b) := by
  unfold count
  induction List.finRange n with
  | nil => rfl
  | cons i rest ih =>
    simp only [List.countP_cons, ih]
    cases ha : a i <;> cases hb : b i <;> simp [unionOf, newIds, ha, hb] <;> omega

-- Probe-only workers account for exactly the gap between traffic and
-- all observed workers. A worker in both categories contributes only once.
theorem probes (waves : List (Wave n)) :
    count (seen waves) =
      count (fun i => waves.any fun w => w.traffic i) +
      count (newIds (fun i => waves.any fun w => w.traffic i)
                    (fun i => waves.any fun w => w.probes i)) := by
  rw [← splitCount]
  congr 1
  funext i
  apply Bool.eq_iff_iff.mpr
  simp only [seen, unionOf, List.any_eq_true, Bool.or_eq_true, and_or_left, exists_or]

-- Extending a run can only add IDs from the unused portion of the roster.
theorem extend (before more : List (Wave n)) :
    count (seen (before ++ more)) =
      count (seen before) + count (newIds (seen before) (seen more)) ∧
    count (seen before) ≤ count (seen (before ++ more)) ∧
    count (seen (before ++ more)) ≤ n := by
  have join : seen (before ++ more) = unionOf (seen before) (seen more) := by
    funext i
    simp [seen, unionOf, List.any_append]
  rw [join]
  refine ⟨splitCount _ _, ?_, ?_⟩
  · rw [splitCount]
    exact Nat.le_add_right _ _
  · unfold count
    simpa using (List.countP_le_length (p := unionOf (seen before) (seen more)) (l := List.finRange n))

-- Both runs report one traffic worker and zero probe workers per wave.
-- Their cumulative counts differ. Keep IDs until the union is computed.
def one (id : Fin 2) : Wave 2 := ⟨fun i => i == id, fun _ => false⟩
def totals (w : Wave n) := (count w.traffic, count w.probes)

theorem countsLoseIdentity :
    [one 0, one 0].map totals = [one 0, one 1].map totals ∧
    count (seen [one 0, one 0]) = 1 ∧ count (seen [one 0, one 1]) = 2 := by decide

#print axioms snapshotStep
#print axioms probes
#print axioms extend
#print axioms countsLoseIdentity
end Seen
