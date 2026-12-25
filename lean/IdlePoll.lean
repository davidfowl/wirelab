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

-- First-byte probe. A short budget goes straight to poll. The requested
-- socket timeout caps one attempt. The kernel may return later.
def probe (limit elapsed cap : Nat) : Option Nat :=
  if cap < limit ∧ elapsed < limit then some (min cap (limit - elapsed)) else none

theorem probe_bound {limit elapsed cap wait : Nat} (positive : 0 < cap)
    (armed : probe limit elapsed cap = some wait) :
    0 < wait ∧ wait ≤ cap ∧ elapsed + wait ≤ limit := by
  unfold probe at armed
  split at armed <;> simp_all <;> omega

-- Each gap charges actual elapsed time for a wait or interrupted attempt.
-- The final read returned data. EOF and terminal errors are outside this model.
def pollLoop (left read : Nat) : List Nat → Bool
  | [] => decide (read < left)
  | gap :: rest => decide (gap < left) && pollLoop (left - gap) read rest

theorem retries (left read : Nat) (gaps : List Nat) :
    pollLoop left read gaps = true ↔ gaps.sum + read < left := by
  induction gaps generalizing left with
  | nil => simp [pollLoop]
  | cons gap rest ih =>
    rw [pollLoop, Bool.and_eq_true, decide_eq_true_eq, ih, List.sum_cons]
    omega

-- With no preceding gaps, the probe itself returned data. Otherwise its
-- EAGAIN or EINTR spends the first gap before switching to the poll loop.
def firstByte (limit elapsed cap read : Nat) (gaps : List Nat) : Bool :=
  match probe limit elapsed cap, gaps with
  | some _, [] => decide (elapsed + read < limit)
  | some _, gap :: rest =>
    decide (elapsed + gap < limit) && pollLoop (limit - (elapsed + gap)) read rest
  | none, _ => pollLoop (limit - elapsed) read gaps

-- Every cap, including 100 ms, gives the same strict time gate for the
-- same total elapsed time. No retry can renew an expired header budget.
theorem firstByte_iff (limit elapsed cap read : Nat) (gaps : List Nat) :
    firstByte limit elapsed cap read gaps = true ↔ elapsed + gaps.sum + read < limit := by
  unfold firstByte
  split <;> simp only [List.sum_nil, List.sum_cons, Bool.and_eq_true,
                       decide_eq_true_eq, retries] <;> omega

example : probe 100000000 0 100000000 = none ∧
    probe 300000000 0 100000000 = some 100000000 ∧
    firstByte 300000000 0 100000000 1 [100000000, 199999999] = false := by decide

#print axioms probe_bound
#print axioms firstByte_iff
end IdlePoll
