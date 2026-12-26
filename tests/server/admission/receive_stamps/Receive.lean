import Std

namespace Receive

-- #165. Natural nanoseconds on one monotonic time base. The observer
-- must establish that these are the same exchange, that [lo, hi] really
-- brackets receipt, and that no intervening send occurred. This says
-- nothing about the server's idle clock, scheduling or TCP delivery bound.

theorem minimum (hi receipt verified nextSend threshold : Nat)
    (rh : receipt ≤ hi) (hv : hi ≤ verified) (vn : verified ≤ nextSend)
    (elapsed : threshold ≤ nextSend - hi) (short : nextSend - verified < threshold) :
    0 < threshold - (nextSend - verified) ∧
    threshold - (nextSend - verified) ≤ verified - hi ∧
    verified - hi ≤ verified - receipt := by
  omega

-- Replay only measured samples. Leave the hidden receipt universally
-- quantified. The two component lengths vary together, in opposite directions.
theorem checked (sent lo hi verified nextSend : Nat)
    (sl : sent ≤ lo) (lh : lo ≤ hi) (hv : hi ≤ verified) (vn : verified ≤ nextSend) :
    ∀ receipt, lo ≤ receipt → receipt ≤ hi →
      nextSend - sent =
        (receipt - sent) + (verified - receipt) + (nextSend - verified) ∧
      lo - sent ≤ receipt - sent ∧ receipt - sent ≤ hi - sent ∧
      verified - hi ≤ verified - receipt ∧ verified - receipt ≤ verified - lo ∧
      nextSend - hi ≤ nextSend - receipt ∧ nextSend - receipt ≤ nextSend - lo ∧
      ∀ threshold, threshold ≤ nextSend - hi → nextSend - verified < threshold →
        0 < threshold - (nextSend - verified) ∧
        threshold - (nextSend - verified) ≤ verified - receipt := by
  intro receipt lr rh
  refine ⟨by omega, by omega, by omega, by omega, by omega, by omega, by omega, ?_⟩
  intro threshold elapsed short
  obtain ⟨positive, lower, actual⟩ := minimum hi receipt verified nextSend threshold rh hv vn elapsed short
  exact ⟨positive, Nat.le_trans lower actual⟩

-- Either endpoint is a possible receipt. Both sides of each bound
-- are attained even for a one-tick interval or an exact timestamp.
theorem tight (sent lo hi verified nextSend : Nat) (lh : lo ≤ hi) :
    (∃ r, lo ≤ r ∧ r ≤ hi ∧ r - sent = lo - sent ∧
          verified - r = verified - lo ∧ nextSend - r = nextSend - lo) ∧
    (∃ r, lo ≤ r ∧ r ≤ hi ∧ r - sent = hi - sent ∧
          verified - r = verified - hi ∧ nextSend - r = nextSend - hi) :=
  ⟨⟨lo, Nat.le_refl _, lh, rfl, rfl, rfl⟩, ⟨hi, lh, Nat.le_refl _, rfl, rfl, rfl⟩⟩

-- Negative control: replacing hi by lo would certify a 100 ms interval
-- from receipt to send for BOTH histories. Both have a 30 ms client pause.
-- Only the earlier receipt actually leaves 70 ms before verification.
theorem ambiguous :
    let lo := 10000000
    let hi := 11000000
    let verified := 80000000
    let nextSend := 110000000
    lo ≤ hi ∧ hi ≤ verified ∧ verified ≤ nextSend ∧
    nextSend - verified = 30000000 ∧
    nextSend - lo = 100000000 ∧ verified - lo = 70000000 ∧
    nextSend - hi < 100000000 ∧ verified - hi < 70000000 := by
  decide

#print axioms minimum
#print axioms checked
#print axioms tight
#print axioms ambiguous
end Receive
