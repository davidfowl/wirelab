import Std

namespace LatencyRank

-- Measured turns may be a subset of the launch used to find both minima.
-- Match percentile() on integer timestamps, before display rounding.
def p99 (n : Nat) (positive : 0 < n) : Fin n := ⟨(n - 1) * 99 / 100, by omega⟩

variable {Turn : Type}

def rank (sample : List Turn) (r : Fin sample.length) (value : Turn → Int) :=
  ((sample.map value).mergeSort (fun x y => decide (x ≤ y)))[r.val]'(by simp)

-- A common translation preserves every comparison, including ties.
theorem ordered (xs : List Int) (c : Int) :
    (xs.map (fun x => x + c)).Pairwise (· ≤ ·) ↔ xs.Pairwise (· ≤ ·) := by
  simp [List.pairwise_map]

theorem shift (sample : List Turn) (r : Fin sample.length) (f : Turn → Int) (c : Int) :
    rank sample r (fun i => f i + c) = rank sample r f + c := by
  have commute := List.map_mergeSort (l := sample.map f) (f := fun x => x + c)
    (r := fun x y => decide (x ≤ y)) (s := fun x y => decide (x ≤ y))
    (by intro x _ y _; simp)
  unfold rank
  simp only [List.map_map, Function.comp_def] at commute
  simp only [← commute, List.getElem_map]

-- Same raw gap and residual assumptions as AdaptiveLatency.legBounds.
-- The two ranks need not come from the same request.
theorem intervals (sample : List Turn) (r : Fin sample.length)
    (inbound outbound gap outside : Turn → Int)
    (k : Int) (legs : ∀ i, 0 ≤ inbound i ∧ 0 ≤ outbound i)
    (raw : ∀ i, gap i = inbound i + k)
    (total : ∀ i, outside i = inbound i + outbound i)
    (first tight : Turn) (minGap : ∀ i, gap first ≤ gap i)
    (minSlack : ∀ i, outside tight - (gap tight - gap first) ≤
                     outside i - (gap i - gap first)) :
    let normalized := fun i => gap i - gap first
    let slack := fun i => outside i - normalized i
    let width := slack tight
    let before := rank sample r normalized
    let after := rank sample r slack
    0 ≤ before ∧ before ≤ rank sample r inbound ∧ rank sample r inbound ≤ before + width ∧
      0 ≤ after - width ∧ after - width ≤ rank sample r outbound ∧ rank sample r outbound ≤ after := by
  intro normalized slack width before after
  have a : before = rank sample r inbound + -inbound first := by
    have eq : normalized = fun i => inbound i + -inbound first := by
      funext i
      simp [normalized, raw]
      omega
    unfold before
    rw [eq, shift]
  have b : after = rank sample r outbound + inbound first := by
    have eq : slack = fun i => outbound i + inbound first := by
      funext i
      simp [slack, normalized, total, raw]
      omega
    unfold after
    rw [eq, shift]
  have base := (legs first).1
  have bound : inbound first ≤ width := by
    have := (legs tight).2
    simp [width, slack, normalized, raw, total]
    omega
  have nonneg (f : Turn → Int) (lo : Int) (h : ∀ i, lo ≤ f i) : lo ≤ rank sample r f := by
    unfold rank
    have mem := List.getElem_mem (l := (sample.map f).mergeSort (fun x y => decide (x ≤ y)))
      (n := r.val) (by simp)
    rw [List.mem_mergeSort, List.mem_map] at mem
    obtain ⟨i, _, hi⟩ := mem
    exact hi ▸ h i
  have early := nonneg normalized 0 (by intro i; unfold normalized; have := minGap i; omega)
  have late := nonneg slack width minSlack
  omega

end LatencyRank
