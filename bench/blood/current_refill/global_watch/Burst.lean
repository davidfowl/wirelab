import Std

-- A lane is a sequence of disjoint service intervals in the window.
-- Each entry of loads is the sum of their lengths, in nanoseconds.
theorem capacity (loads : List Nat) (window : Nat)
    (fit : ∀ t ∈ loads, t ≤ window) :
    loads.sum ≤ loads.length * window := by
  induction loads with
  | nil => simp
  | cons t ts ih =>
    have tail := ih (fun s h => fit s (by simp [h]))
    have head := fit t (by simp)
    simp only [List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
    omega

theorem required (loads : List Nat) (window jobs floor : Nat)
    (fit : ∀ t ∈ loads, t ≤ window)
    (work : jobs * floor ≤ loads.sum) :
    jobs * floor ≤ loads.length * window :=
  Nat.le_trans work (capacity loads window fit)

-- For the recorded 65 starts in 16,241,097 ns. Treat the strict
-- deadline as inclusive to give the candidate more time.
theorem fourCannotDrain (loads : List Nat)
    (fit : ∀ t ∈ loads, t ≤ 1016241097)
    (work : 65 * 100000000 ≤ loads.sum) : 7 ≤ loads.length := by
  have h := required loads 1016241097 65 100000000 fit work
  omega

theorem graceAndDrain (loads : List Nat)
    (fit : ∀ t ∈ loads, t ≤ 1016241097)
    (work : 65 * 150000000 ≤ loads.sum) : 10 ≤ loads.length := by
  have h := required loads 1016241097 65 150000000 fit work
  omega

-- A stronger bound when a reservation stays on one lane and occupies
-- one uninterrupted interval. Six complete 150 ms intervals fit per lane.
theorem wholeReservations (counts : List Nat)
    (fit : ∀ n ∈ counts, n * 150000000 ≤ 1016241097)
    (jobs : counts.sum = 65) : 11 ≤ counts.length := by
  have six : ∀ n ∈ counts, n ≤ 6 := by
    intro n h
    have space := fit n h
    omega
  have total := capacity counts 6 six
  omega

def main (args : List String) : IO Unit := do
  let some [jobs, spread, grace, drain] := args.mapM String.toNat?
    | throw (IO.userError "expected jobs, start spread, grace and drain in ns")
  let window := spread + 1000000000
  for floor in [drain, drain + grace] do
    IO.println ((jobs * floor + window - 1) / window)
