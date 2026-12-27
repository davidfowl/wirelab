import Std

namespace Bound

-- A nonempty finished batch has at least one side that cannot be
-- dispatched because of cost or the batch deadline. Either one ran
-- inline, or the whole batch was forced to the pool or taken over.
structure Batch where
  found : Nat
  byCost : Nat
  byTime : Nat
  first : byCost + byTime + 1 ≤ found

theorem eligible (bs : List Batch) :
    (bs.map Batch.byCost).sum + (bs.map Batch.byTime).sum + bs.length ≤
      (bs.map Batch.found).sum := by
  induction bs with
  | nil => simp
  | cons x xs ih =>
    have := x.first
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    omega

-- Votes on the second and subsequent sides cannot remove even half
-- the observed transfers when other causes alone exceed the cost count.
-- This is an upper bound at fixed batches, not a prediction of CPU.
theorem minority (cost other : Nat) (h : cost < other) :
    2 * cost < cost + other := by omega

end Bound

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [found, batches, direct, cost, budget, pause, limit, drain,
              localCount, pool, reads, writes, watches, replaced, returned,
              sleeping, wakes, initial] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected seventeen counters and initial count")
    let valid := 0 < batches ∧ batches ≤ found ∧ found ≤ 256 * batches ∧
        cost + budget + batches ≤ found ∧ wakes ≤ batches ∧
        watches = initial + replaced ∧ returned = replaced ∧
        sleeping ≤ replaced ∧ replaced ≤ batches ∧ localCount = direct ∧
        pool = cost + budget + pause + limit + drain ∧
        found = localCount + pool ∧ found = reads + writes
    IO.println (decide valid)
