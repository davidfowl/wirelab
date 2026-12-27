import Std

namespace Latency

-- Per-request durations on the client clock in nanoseconds. Dispatch
-- begins at wave release. Exchange runs from starting the write through
-- checking the reply. The two intervals meet at the same timestamp.
structure Sample where
  dispatch : Nat
  exchange : Nat

def elapsed (s : Sample) := s.dispatch + s.exchange

def count (f : Sample → Nat) (bound : Nat) (xs : List Sample) : Nat :=
  (xs.filter (fun s => decide (f s ≤ bound))).length

-- The nearest-rank quantile is the least threshold covering rank items.
def AtRank (xs : List Sample) (rank : Nat) (f : Sample → Nat) (q : Nat) : Prop :=
  rank ≤ count f q xs ∧ ∀ t, rank ≤ count f t xs → q ≤ t

theorem covers (xs : List Sample) (f : Sample → Nat) (q t : Nat)
    (h : ∀ s ∈ xs, f s ≤ q → elapsed s ≤ t) :
    count f q xs ≤ count elapsed t xs := by
  induction xs with
  | nil => simp [count]
  | cons x xs ih =>
    have rest := ih (fun s hs => h s (by simp [hs]))
    have head := h x (by simp)
    unfold count at *
    by_cases hx : f x ≤ q
    · simp [hx, head hx, rest]
    · by_cases ht : elapsed x ≤ t <;> simp [hx, ht] <;> omega

-- The p99s of the two parts need not come from the same sample.
-- Either part's maximum is a valid allowance for the other part.
theorem upper (xs : List Sample) (rank d e t dmax emax : Nat)
    (hd : AtRank xs rank Sample.dispatch d)
    (he : AtRank xs rank Sample.exchange e)
    (ht : AtRank xs rank elapsed t)
    (maxD : ∀ s ∈ xs, s.dispatch ≤ dmax)
    (maxE : ∀ s ∈ xs, s.exchange ≤ emax) :
    t ≤ min (d + emax) (dmax + e) := by
  apply Nat.le_min.mpr
  constructor
  · exact ht.2 _ (Nat.le_trans hd.1 (covers xs _ _ _ (fun s hs h => Nat.add_le_add h (maxE s hs))))
  · exact ht.2 _ (Nat.le_trans he.1 (covers xs _ _ _ (fun s hs h => Nat.add_le_add (maxD s hs) h)))

-- Reports print hundredths of a microsecond. Each rounding can shift
-- the observation by five ns. The printed units are integers.
def Rounded (n units : Nat) := n ≤ units * 10 + 5 ∧ units * 10 ≤ n + 5

theorem rounding (x y t a b c : Nat)
    (sum : t ≤ x + y) (hx : Rounded x a) (hy : Rounded y b) (ht : Rounded t c) :
    c ≤ a + b + 1 := by
  unfold Rounded at *
  omega

#print axioms upper
#print axioms rounding
end Latency
