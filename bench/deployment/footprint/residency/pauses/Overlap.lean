import Std

namespace Overlap

-- All timestamps are integer nanoseconds. A single unknown offset translates
-- both driver stamps. A shared instant alone does not establish causation.
def shared (o release finish start stop : Nat) : Prop :=
  ∃ t, o + release ≤ t ∧ t < o + finish ∧ start ≤ t ∧ t < stop

def classify (lo hi release finish start stop : Nat) : String :=
  if hi + release < stop ∧ start < lo + finish then "always"
  else if hi + finish ≤ start ∨ stop ≤ lo + release then "never"
  else "maybe"

variable {lo hi release finish start stop : Nat}

theorem correct (bounds : lo ≤ hi) (driver : release < finish) (pause : start < stop) :
    let hits := fun o => shared o release finish start stop
    let result := classify lo hi release finish start stop
    (result = "always" ↔ ∀ o, lo ≤ o → o ≤ hi → hits o) ∧
    (result = "never" ↔ ¬ ∃ o, lo ≤ o ∧ o ≤ hi ∧ hits o) ∧
    (result = "maybe" ↔ (∃ o, lo ≤ o ∧ o ≤ hi ∧ hits o) ∧
                        (∃ o, lo ≤ o ∧ o ≤ hi ∧ ¬ hits o)) := by
  have allHits : (∀ o, lo ≤ o → o ≤ hi → shared o release finish start stop) ↔
      hi + release < stop ∧ start < lo + finish := by
    constructor
    · intro h
      obtain ⟨_, ha⟩ := h lo (Nat.le_refl _) bounds
      obtain ⟨_, hb⟩ := h hi bounds (Nat.le_refl _)
      omega
    · intro h o a b
      exact ⟨max start (o + release), by omega⟩
  have someHit : (∃ o, lo ≤ o ∧ o ≤ hi ∧ shared o release finish start stop) ↔
      start < hi + finish ∧ lo + release < stop := by
    constructor
    · rintro ⟨_, _, _, _, _⟩
      omega
    · intro h
      -- A hit can occur strictly between two non-overlapping endpoints.
      let o := max lo (start + 1 - finish)
      exact ⟨o, by omega, by omega, max start (o + release), by omega⟩
  have someMiss : (∃ o, lo ≤ o ∧ o ≤ hi ∧ ¬ shared o release finish start stop) ↔
      ¬ (hi + release < stop ∧ start < lo + finish) := by
    rw [← allHits]
    simp only [Classical.not_forall, Classical.not_imp, exists_prop]
  dsimp only
  rw [allHits, someHit, someMiss]
  unfold classify
  split
  · simp <;> omega
  · split <;> simp <;> omega

#guard classify 0 0 1 3 3 5 == "never"
#guard classify 0 0 3 5 1 3 == "never"
#guard classify 0 2 1 2 2 3 == "maybe"   -- only offset 1 hits
#guard classify 0 2 1 2 1 4 == "always"
#guard classify 0 2 1 2 1 3 == "maybe"

end Overlap

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [lo, hi, r, f, a, b] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected lo hi release finish start stop")
    unless lo ≤ hi ∧ r < f ∧ a < b do throw (IO.userError "invalid intervals")
    IO.println (Overlap.classify lo hi r f a b)
