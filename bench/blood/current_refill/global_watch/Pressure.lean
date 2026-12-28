import Std

-- Each listener wait under the socket lock reports the level at that
-- instant. Each intervening drain publishes an epoch change or blocks
-- reservation by leaving the mirror vacant. No epoch wraparound.
theorem liveAtReservation (atProbe atGrant before after : Nat)
    (present : atProbe > 0)
    (publication : atGrant < atProbe → before < after)
    (unchanged : before = after) : atGrant > 0 := by
  omega

-- Successful setup only. Each full watch owns at most one registration,
-- regardless of how many times it observes a listener with queued work.
def opens (checks : List Nat) : Nat := (checks.filter (0 < ·)).length

theorem registrationBound (checks : List Nat) :
    opens checks ≤ checks.length ∧ opens checks ≤ checks.sum := by
  induction checks with
  | nil => simp [opens]
  | cons n ns ih =>
    unfold opens at *
    cases n <;> simp [List.filter] <;> omega
