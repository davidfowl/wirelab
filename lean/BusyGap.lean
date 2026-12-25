import Std

namespace BusyGap

-- #147. The worker marks the wait after writing a reply. The client may
-- verify that reply before or after the mark, even after selection. Use
-- nanoseconds on one monotonic clock, except for the two whole-ms samples.
-- The observer must establish socket identity and an uninterrupted wait.

-- Split the selected interval at verification. Nat subtraction clips both
-- portions to zero when the observation is outside the interval.
theorem split (mark candidate received : Nat) :
    candidate - mark =
      (min candidate received - mark) + (candidate - max received mark) := by
  omega

-- IdleSlots requires 100 whole ticks (local policy, RFC 9112 §9.5).
-- At most the client pause can fit between verification and selection
-- when the candidate was logged by the time the next send began.
theorem overlap (mark stamp scan candidate received follow : Nat)
    (hm : mark / 1000000 = stamp) (he : stamp + 100 ≤ scan)
    (hc : scan ≤ candidate / 1000000) (hr : received ≤ follow)
    (hf : candidate ≤ follow) :
    99000001 - (follow - received) ≤ min candidate received - mark := by
  have age : 99000001 ≤ candidate - mark := by omega
  rw [split mark candidate received] at age
  omega

theorem bound (mark stamp scan candidate received follow : Nat)
    (hm : mark / 1000000 = stamp) (he : stamp + 100 ≤ scan)
    (hc : scan ≤ candidate / 1000000) (hr : received ≤ follow)
    (hf : candidate ≤ follow) :
    99000001 - (follow - received) ≤ received - mark := by
  have := overlap mark stamp scan candidate received follow hm he hc hr hf
  omega

-- No larger lower bound depending only on the pause works. The mark
-- falls at the last nanosecond of a tick, the scan at the first of tick 100.
theorem tight (pause : Nat) :
    ∃ mark candidate received follow : Nat,
      mark / 1000000 + 100 ≤ candidate / 1000000 ∧
      received ≤ follow ∧ candidate ≤ follow ∧ follow - received = pause ∧
      min candidate received - mark = 99000001 - pause := by
  let received := 999999 + (99000001 - pause)
  refine ⟨999999, 100000000, received, received + pause, ?_⟩
  dsimp [received]
  omega

-- Synthetic positions on the same clock. Both servers send the previous
-- reply at 1 ms, mark idle at 2 ms and see a queued client. One selects
-- after 99 ticks, the other after 100. The client observes the same reply,
-- 30 ms pause, follow-up and EOF. These orders model no TCP delivery bound.
structure Client where
  send : Nat
  received : Nat
  follow : Nat
  eof : Nat

def compatible (c : Client) (wrote mark queued candidate closed : Nat) : Prop :=
  c.send ≤ wrote ∧ wrote ≤ c.received ∧ c.received ≤ c.follow ∧ c.follow ≤ c.eof ∧
  wrote ≤ mark ∧ mark ≤ queued ∧ queued ≤ candidate ∧
  candidate ≤ closed ∧ closed ≤ c.follow

theorem needWorkerEvents :
    ¬ ∃ eligible : Client → Bool, ∀ c wrote mark queued candidate closed,
      compatible c wrote mark queued candidate closed →
      (eligible c = true ↔ mark / 1000000 + 100 ≤ candidate / 1000000) := by
  rintro ⟨eligible, classify⟩
  let c : Client := ⟨0, 90000000, 120000000, 121000000⟩
  have ok := classify c 1000000 2000000 80000000 102000000 110000000 (by unfold compatible; decide)
  have early := classify c 1000000 2000000 80000000 101000000 110000000 (by unfold compatible; decide)
  exact (by decide : ¬ (2000000 / 1000000 + 100 ≤ (101000000 : Nat) / 1000000))
    (early.mp (ok.mpr (by decide)))

#print axioms split
#print axioms overlap
#print axioms bound
#print axioms tight
#print axioms needWorkerEvents
end BusyGap
