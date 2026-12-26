import Std

namespace Burst

-- Nanoseconds for one GET, from the same client's monotonic clock.
structure Timing where
  lag : Nat
  exchange : Nat

def finish (t : Timing) := t.lag + t.exchange

-- A percentile claim supplies a lower bound on how many samples
-- fall at or below a threshold. The peak must cover every sample.
theorem countBound (rows : List Timing) (first other : Timing → Nat)
    (split : ∀ t, finish t = first t + other t) (threshold peak : Nat)
    (bounded : ∀ t ∈ rows, other t ≤ peak) :
    (rows.filter (fun t => decide (first t ≤ threshold))).length ≤
    (rows.filter (fun t => decide (finish t ≤ threshold + peak))).length := by
  induction rows with
  | nil => simp
  | cons t rest ih =>
    have upper := bounded t (by simp)
    have tail := ih (fun u hu => bounded u (by simp [hu]))
    by_cases h : first t ≤ threshold
    · have done : finish t ≤ threshold + peak := by rw [split]; omega
      simpa [List.filter, h, done] using tail
    · by_cases done : finish t ≤ threshold + peak
      · simp [List.filter, h, done]
        omega
      · simpa [List.filter, h, done] using tail

theorem completion (rows : List Timing) (k lagQ exchangeQ lagMax exchangeMax : Nat)
    (lags : k ≤ (rows.filter (fun t => decide (t.lag ≤ lagQ))).length)
    (exchanges : k ≤ (rows.filter (fun t => decide (t.exchange ≤ exchangeQ))).length)
    (lagBound : ∀ t ∈ rows, t.lag ≤ lagMax)
    (exchangeBound : ∀ t ∈ rows, t.exchange ≤ exchangeMax) :
    k ≤ (rows.filter (fun t =>
      decide (finish t ≤ min (lagQ + exchangeMax) (exchangeQ + lagMax)))).length := by
  rcases Nat.le_total (lagQ + exchangeMax) (exchangeQ + lagMax) with h | h
  · rw [Nat.min_eq_left h]
    exact Nat.le_trans lags (countBound rows Timing.lag Timing.exchange
      (fun _ => rfl) lagQ exchangeMax exchangeBound)
  · rw [Nat.min_eq_right h]
    exact Nat.le_trans exchanges (countBound rows Timing.exchange Timing.lag
      (fun t => Nat.add_comm t.lag t.exchange) exchangeQ lagMax lagBound)

-- A bound for 99 of 100 observations on each component separately
-- need not cover 99 completions when the two outliers differ.
def disjoint := [Timing.mk 10 1, Timing.mk 1 10] ++ List.replicate 98 (Timing.mk 1 1)
example :
    (disjoint.filter (fun t => decide (t.lag ≤ 1))).length = 99 ∧
    (disjoint.filter (fun t => decide (t.exchange ≤ 1))).length = 99 ∧
    (disjoint.filter (fun t => decide (finish t ≤ 2))).length = 98 := by decide

end Burst
