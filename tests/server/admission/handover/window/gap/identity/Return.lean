import Gap

namespace Return
open Window

-- Timing eligibility for one scan. Before 700 ms of idle time, each
-- possible move during this wait starts its own 400 ms interval.
theorem eligible (mine now moved : Nat) (during : mine ≤ moved)
    (early : now < mine + window) :
    Gap.wait mine now moved ≤ now - mine ↔ moved + Gap.gap ≤ now := by
  have blocked : now - mine < threshold mine now moved := by
    unfold threshold quiet window at *
    repeat' split
    all_goals omega
  have := Gap.earlier mine now moved
  omega

-- An interval observation includes both endpoints. The earliest possible
-- move decides when we can first lose certainty that every scan must wait.
theorem allBlocked (mine now lower upper : Nat) (during : mine ≤ lower)
    (bounds : lower ≤ upper) (early : now < mine + window) :
    (∀ moved, lower ≤ moved → moved ≤ upper → now - mine < Gap.wait mine now moved) ↔
    now < lower + Gap.gap := by
  constructor
  · intro blocked
    have first := blocked lower (by omega) bounds
    have := eligible mine now lower during early
    omega
  · intro before moved lo _
    have := eligible mine now moved (by omega) early
    omega

-- This sufficient bound holds even after the 700 ms cap takes effect.
theorem afterLatest (mine now lower upper : Nat) (during : mine ≤ lower)
    (after : upper + Gap.gap ≤ now) :
    ∀ moved, lower ≤ moved → moved ≤ upper → Gap.wait mine now moved ≤ now - mine := by
  intro moved lo hi
  exact Gap.afterGap mine now moved (by omega) (by omega)

-- Before the cap the latest-move bound is necessary as well.
theorem allEligible (mine now lower upper : Nat) (during : mine ≤ lower)
    (bounds : lower ≤ upper) (early : now < mine + window) :
    (∀ moved, lower ≤ moved → moved ≤ upper → Gap.wait mine now moved ≤ now - mine) ↔
    upper + Gap.gap ≤ now := by
  constructor
  · intro allowed
    exact (eligible mine now upper (by omega) early).mp (allowed upper bounds (by omega))
  · exact afterLatest mine now lower upper during

-- At 550 ms, moving at 20 ms allows a scan. Changing only the move to
-- 220 ms blocks it. Neither result predicts queue state or socket closure.
theorem flip (mine : Nat) :
    Gap.wait mine (mine + 550_000_000) (mine + 20_000_000) ≤ 550_000_000 ∧
    550_000_000 < Gap.wait mine (mine + 550_000_000) (mine + 220_000_000) := by
  have early : mine + 550_000_000 < mine + window := by unfold window; omega
  have first := eligible mine _ (mine + 20_000_000) (by omega) early
  have last := eligible mine _ (mine + 220_000_000) (by omega) early
  unfold Gap.gap at first last
  omega

end Return
