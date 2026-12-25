import Std

namespace IdlePoll

-- #131. Phase::Budget keeps nanoseconds. Linux poll takes a signed
-- millisecond count and treats negative values as infinite waits.
def millis (ns : Nat) : Nat := min ((ns + 999999) / 1000000) 2147483647

-- Relate the capped conversion to a specification in the original units.
-- Below the cap this is the smallest whole millisecond covering the gap.
-- Above it we must recheck the same clock after a partial wait.
theorem wait_spec (ns : Nat) (positive : 0 < ns) :
    0 < millis ns ∧ millis ns ≤ 2147483647 ∧
    (∀ n, n < millis ns → n * 1000000 < ns) ∧
    (ns ≤ millis ns * 1000000 ∨ millis ns = 2147483647) := by
  unfold millis
  refine ⟨?_, ?_, ?_, ?_⟩
  · omega
  · omega
  · intro n smaller
    omega
  · omega

-- Ceiling arithmetic fits u128 for the u64 budget accepted by the server.
theorem fits (ns : Nat) (limit : ns < 2^64) :
    ns + 999999 < 2^128 ∧ millis ns < 2^31 := by
  unfold millis
  omega

-- Elapsed includes scheduler delay, signals and spurious readiness.
-- Even a successful poll cannot admit bytes after the absolute deadline.
-- This uses the post-read check in phase.rs, independent of poll's result.
def accept (limit elapsed wait read : Nat) : Bool :=
  decide (elapsed < limit) &&
  decide (wait < limit - elapsed) &&
  decide (read < limit - (elapsed + wait))

theorem original_budget (limit elapsed wait read : Nat) :
    accept limit elapsed wait read = true ↔ elapsed + wait + read < limit := by
  simp only [accept, Bool.and_eq_true, decide_eq_true_eq]
  omega

example : millis 1 = 1 ∧ millis 1000000 = 1 ∧ millis 1000001 = 2 ∧
    millis (2147483647 * 1000000 + 1) = 2147483647 := by decide

end IdlePoll
