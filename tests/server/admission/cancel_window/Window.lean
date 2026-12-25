import Std

namespace CancelWindow

-- #151. All samples use a common monotonic nanosecond clock. Cancel is
-- the worker observing idle read cancellation. Stopped is the receive
-- shutdown call and logged is its return marker. Arrival is the time the
-- last byte of this GET reaches the peer, if delivered. This model assumes
-- no TCP latency bound, including relative to the return of sendall.
def possible (cancel start sent logged arrival stopped : Nat) : Prop :=
  start ≤ sent ∧ start ≤ arrival ∧ cancel ≤ stopped ∧ stopped ≤ logged

-- Hide the peek. Keep *both* send timestamps and the same shutdown call
-- in two histories. Even if sendall returned before the shutdown log and
-- all bytes arrived by that log, their order relative to shutdown can vary.
-- Two distinct arrival ticks fit before or at the log if we have 3 ns.
theorem ambiguous (cancel start sent logged : Nat)
    (hc : cancel < start) (hs : start ≤ sent) (hl : start < logged) :
    ∃ stopped early late,
      possible cancel start sent logged early stopped ∧
      possible cancel start sent logged late stopped ∧
      cancel < early ∧ early < stopped ∧ stopped < late ∧
      (start + 3 ≤ logged → late ≤ logged) := by
  refine ⟨min (start + 2) logged, min (start + 1) (logged - 1), start + 3, ?_⟩
  unfold possible
  omega

-- Trust the private observer and its socket identity. The probe can match
-- at most the number of bytes of this isolated GET that have arrived by
-- the peek marker, which it emits before calling shutdown. A strict prefix
-- can be present before arrival. Equal clock readings allow program order
-- but establish no strictly positive interval between the operations.
def observed (expected matched peek arrival stopped : Nat) : Prop :=
  (0 < matched → peek < arrival → matched < expected) ∧ peek ≤ stopped

theorem window (cancel start sent logged expected matched peek : Nat)
    (hc : cancel < start) (hs : start < peek)
    (hn : 0 < expected) (he : matched = expected) :
    ∀ arrival stopped,
      possible cancel start sent logged arrival stopped →
      observed expected matched peek arrival stopped →
      cancel < arrival ∧ start ≤ arrival ∧ arrival ≤ peek ∧
      peek ≤ stopped ∧ stopped ≤ logged ∧
      0 < peek - start ∧ 0 < start - cancel ∧ start - cancel ≤ arrival - cancel ∧
      arrival - cancel ≤ peek - cancel ∧ peek - cancel ≤ stopped - cancel ∧
      stopped - cancel ≤ logged - cancel := by
  intro arrival stopped history sample
  unfold possible at history
  unfold observed at sample
  omega

-- A short peek alone leaves the last byte free to arrive after shutdown.
theorem shortPeek :
    possible 1 2 3 8 7 6 ∧ observed 37 36 5 7 6 ∧ 6 < 7 := by
  unfold possible observed
  decide

-- The late control does not assume that this GET is ever delivered.
theorem late (cancel logged close start : Nat)
    (hr : logged ≤ close) (hl : close < start) :
    ∀ stopped, cancel ≤ stopped → stopped ≤ logged → stopped < start := by
  intros
  omega

#print axioms ambiguous
#print axioms window
#print axioms shortPeek
#print axioms late
end CancelWindow
