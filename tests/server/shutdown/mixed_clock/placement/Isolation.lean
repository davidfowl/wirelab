import Std

namespace Isolation

-- Nanoseconds on one monotonic clock. Reader 1 stays paused. The observer
-- wraps read 2, then checks read 3. Its queue samples bracket read_writer,
-- so the closing sample can come AFTER the EOF timestamp for reader 2.
structure Reads where
  stop : Nat
  enter2 : Nat
  sampleA : Nat
  sampleB : Nat
  leave2 : Nat
  enter3 : Nat
  eof3 : Nat

-- Assume the wait charged to this thread fits inside the sampling window.
-- The ordering alone cannot certify the platform's accounting.
def fits (r : Reads) (wait : Nat) : Prop :=
  r.stop ≤ r.enter2 ∧ r.enter2 < r.sampleA ∧ r.sampleA + wait ≤ r.sampleB ∧
  r.sampleB < r.leave2 ∧ r.leave2 ≤ r.enter3 ∧ r.enter3 ≤ r.eof3

def grace : Nat := 1_000_000_000

theorem elapsed (r : Reads) (wait : Nat) (h : fits r wait) :
    wait + (r.eof3 - r.enter3) ≤ r.eof3 - r.stop := by
  unfold fits at h
  omega

-- A timely third read gets at most what remains of the original second.
theorem remaining (r : Reads) (wait : Nat) (h : fits r wait)
    (timely : r.eof3 - r.stop ≤ grace) :
    r.eof3 - r.enter3 ≤ grace - (r.enter3 - r.stop) ∧
    grace - (r.enter3 - r.stop) ≤ grace - wait := by
  unfold fits at h
  omega

-- Synthetic example. The same timestamps permit 10 or 700 ms of waiting.
def sample : Reads := ⟨0, 10_000_000, 20_000_000, 750_000_000,
                        780_000_000, 800_000_000, 900_000_000⟩

theorem sameTimes : fits sample 10_000_000 ∧ fits sample 700_000_000 := by
  unfold fits sample
  decide

-- Allow a server on a separate CPU to run continuously from stop until
-- before the observer leaves read 2. No causal ordering with the wait.
def possible (r : Reads) (wait cpu : Nat) : Prop :=
  fits r wait ∧ r.stop + cpu < r.leave2

-- Subtracting the same 700 ms gives 200 ms for both possible schedules.
-- Even in this restricted model it bounds server CPU in neither direction.
theorem overlap :
    let residual := sample.eof3 - sample.stop - 700_000_000
    possible sample 700_000_000 100_000_000 ∧
    possible sample 700_000_000 600_000_000 ∧
    100_000_000 < residual ∧ residual < 600_000_000 := by
  unfold possible fits sample
  decide

#print axioms elapsed
#print axioms remaining
#print axioms sameTimes
#print axioms overlap
end Isolation
