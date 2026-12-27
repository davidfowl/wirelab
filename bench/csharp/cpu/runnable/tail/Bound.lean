import Std

namespace Tail

/-!
# Leg totals on the same K requests

Span.lean derives the per-request intervals for one launch. Here each row
already has the launch minimum raw gap subtracted. Assume successful matching,
equal clock rates and one unknown offset x across the launch. The caller
selects the slowest K by client duration once, keeping each pair intact.
The theorem works for any such fixed list. It does not check the selection,
the matching or the clocks.
-/

structure Row where
  gap : Int
  outside : Int

def total (rows : List Row) (f : Row → Int) := (rows.map f).sum
def inbound (x : Int) (r : Row) := r.gap + x
def outbound (x : Int) (r : Row) := r.outside - r.gap - x

-- Moving x transfers exactly K*x ticks between the two sums.
theorem transfer (rows : List Row) (x : Int) :
    total rows (inbound x) = total rows Row.gap + rows.length * x ∧
    total rows (outbound x) = total rows Row.outside - total rows Row.gap - rows.length * x := by
  induction rows with
  | nil => simp [total]
  | cons r rs ih =>
    simp only [total, List.map_cons, List.sum_cons, List.length_cons,
      Int.natCast_add, Int.natCast_one, Int.add_mul, Int.one_mul] at *
    unfold inbound outbound at *
    omega

theorem bounds (rows : List Row) (x width : Int) (lo : 0 ≤ x) (hi : x ≤ width)
    (valid : ∀ r ∈ rows, 0 ≤ r.gap ∧ width ≤ r.outside - r.gap) :
    let g := total rows Row.gap
    let slack := total rows Row.outside - g
    let span := (rows.length : Int) * width
    let i := total rows (inbound x)
    let o := total rows (outbound x)
    0 ≤ g ∧ g ≤ i ∧ i ≤ g + span ∧
    0 ≤ slack - span ∧ slack - span ≤ o ∧ o ≤ slack ∧
    i + o = total rows Row.outside := by
  have nonneg : 0 ≤ total rows Row.gap ∧
      total rows Row.gap + rows.length * width ≤ total rows Row.outside := by
    induction rows with
    | nil => simp [total]
    | cons r rs ih =>
      have head := valid r (by simp)
      specialize ih (fun s hs => valid s (List.mem_cons_of_mem _ hs))
      simp only [total, List.map_cons, List.sum_cons, List.length_cons,
        Int.natCast_add, Int.natCast_one, Int.add_mul, Int.one_mul] at ih ⊢
      omega
  have step := transfer rows x
  have lower := Int.mul_nonneg (Int.ofNat_nonneg rows.length) lo
  have upper := Int.mul_le_mul_of_nonneg_left hi (Int.ofNat_nonneg rows.length)
  dsimp only
  omega

-- An excluded faster row (gap 0, outside 3) sets both launch minima.
-- The same two slow rows admit opposite majorities. The inbound
-- share of the 20 outside ticks can range from 7/20 to 13/20.
example :
    let rows : List Row := [⟨3, 10⟩, ⟨4, 10⟩]
    (∀ r ∈ rows, 0 ≤ r.gap ∧ 3 ≤ r.outside - r.gap) ∧
    total rows (inbound 0) < total rows (outbound 0) ∧
    total rows (outbound 3) < total rows (inbound 3) := by decide

-- A sample after ProduceAsync may follow client verification. Compare
-- the duration since body submission with the outbound leg at both
-- extreme offsets. Equality is not a strictly later observation.
theorem late (r : Row) (duration width : Int) (valid : 0 ≤ width) :
    ((∀ x, 0 ≤ x → x ≤ width → outbound x r < duration) ↔
      r.outside - r.gap < duration) ∧
    ((∃ x, 0 ≤ x ∧ x ≤ width ∧ outbound x r < duration) ↔
      r.outside - r.gap - width < duration) := by
  unfold outbound
  constructor
  · constructor
    · intro h
      simpa using h 0 (by decide) valid
    · intro h x lo hi
      omega
  · constructor
    · rintro ⟨x, lo, hi, h⟩
      omega
    · exact fun h => ⟨width, valid, by omega, h⟩

end Tail
