import Std

namespace Restore

-- Natural nanoseconds. The two wall samples bracket the restore call,
-- including instrumentation. A threshold crossing locates a wall-clock
-- instant, not a particular instruction or the cause of a delay.
abbrev threshold : Nat := 100000000

theorem checked (start lo hi finish : Nat)
    (sl : start ≤ lo) (lh : lo ≤ hi) (hf : hi ≤ finish) :
    finish - start = (lo - start) + (hi - lo) + (finish - hi) ∧
    (lo - start < threshold ∧ threshold ≤ hi - start ↔
      lo < start + threshold ∧ start + threshold ≤ hi) ∧
    (lo - start < threshold → threshold ≤ hi - start →
      0 < threshold - (lo - start) ∧ threshold - (lo - start) ≤ hi - lo ∧
      threshold ≤ finish - start) := by
  unfold threshold
  omega

-- Assume the same thread, exact comparable clocks and nested samples.
-- cpu counts running time between the inner samples. left and right count
-- only running time in the uncovered ends of the outer wall interval.
-- A bound on their sum is an extra premise, not supplied by these clocks.
theorem bounds (lo hi cpu left right off epsilon : Nat)
    (ordered : lo ≤ hi)
    (account : hi - lo = left + cpu + right + off)
    (ends : left + right ≤ epsilon) :
    hi - lo - cpu = off + (left + right) ∧
    hi - lo - cpu - epsilon ≤ off ∧ off ≤ hi - lo - cpu ∧
    (off < hi - lo - cpu ↔ 0 < left + right) ∧
    (threshold + epsilon ≤ hi - lo - cpu → threshold ≤ off) := by
  have elapsed : hi = lo + (left + cpu + right + off) := by omega
  clear ordered account
  omega

-- Without a bound on the ends the same wall and CPU deltas can even
-- place the true off-CPU duration on opposite sides of the threshold.
theorem uncertain :
    let wall := 101000000
    let cpu := 1000000
    wall = cpu + 0 + threshold ∧
    wall = cpu + 1 + (threshold - 1) ∧ threshold - 1 < threshold := by
  decide

-- Even granting an exact CPU total for the whole bracket, any positive
-- off-CPU remainder admits opposite attributions. This additive model
-- assumes disjoint categories solely for the example. It does not infer
-- whether the thread was blocked on the GIL or runnable but unscheduled.
theorem ambiguous (wall running : Nat) (gap : running < wall) :
    ∃ gil other : Nat, 0 < gil ∧ 0 < other ∧
      wall = running + gil + 0 ∧ wall = running + 0 + other := by
  exact ⟨wall - running, wall - running, by omega, by omega, by omega, by omega⟩

#print axioms checked
#print axioms bounds
#print axioms uncertain
#print axioms ambiguous
end Restore
