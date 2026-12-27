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

-- Same ordered batches, same inputs up to the choice. A pause,
-- worker cap or an already queued side sets force.
def pool (threshold served elapsed limit : Nat) (force share : Bool) : Prop :=
  force = true ∨ served ≠ 0 ∧ (share = true ∧ served ≥ threshold ∨ elapsed > limit)

theorem onlySecond (served elapsed limit : Nat) (force share : Bool) :
    (pool 1 served elapsed limit force share ∧ ¬pool 2 served elapsed limit force share) ↔
    force = false ∧ served = 1 ∧ share = true ∧ elapsed ≤ limit := by
  cases force <;> cases share <;> simp [pool] <;> omega

theorem noNewQueue (served elapsed limit : Nat) (force share : Bool) :
    pool 2 served elapsed limit force share → pool 1 served elapsed limit force share := by
  cases force <;> cases share <;> simp [pool] <;> omega

-- Equal ordered scans of monotone, nonwrapping counters include the
-- value at any instant in the interval between the scans.
theorem stable {n : Nat} (first atCut last : Fin n → Nat)
    (bounds : ∀ i, first i ≤ atCut i ∧ atCut i ≤ last i)
    (same : first = last) : first = atCut := by
  subst last
  exact funext fun i => Nat.le_antisymm (bounds i).1 (bounds i).2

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
