import Timing

open BloodBusy

-- Could the worker have completed a compliant idle retirement before a
-- given client sample? The idle mark can be no earlier than the prior GET.
theorem window (prev sample : Nat) :
    (∃ mark selected retired, fits prev mark selected retired sample) ↔
    prev + floorNs < sample := by
  constructor
  · rintro ⟨mark, h⟩
    obtain ⟨_, _⟩ := (possible _ _ _).mp h
    omega
  · intro h
    exact ⟨prev, (possible _ _ _).mpr ⟨Nat.le_refl _, h⟩⟩

-- Launch 5, client 3. Relative ns from the start of follow-up 13.
-- test_report checks these differences against the saved reset trace.
example : ¬ ∃ m s r, fits 0 m s r 40503945 := by
  rw [window]
  unfold floorNs
  decide

-- A witness inside the next send interval. No worker log establishes
-- that this particular retirement (or any retirement) took place.
example : ∃ m s r, fits 0 m s r 106209145 ∧ 40503945 < s := by
  exact ⟨1000000, 102000000, 103000000, by unfold fits floorNs; decide⟩

-- The strict boundary matters even at equality.
example : ¬ ∃ m s r, fits 0 m s r 100000000 := by
  rw [window]
  unfold floorNs
  decide

#print axioms window
