import Std

namespace Grace

-- One stable snapshot of should_give_up. Assume full occupancy, a queued
-- peer, unchanged release counter, empty receives and no GIVEN_UP slots.
-- Active slots are omitted. Ages are elapsed ns on a common clock.
-- This models eligibility, not concurrent scans or eventual admission.
inductive Policy where
  | stock | age | ranked
  deriving DecidableEq

structure Wait where
  ns : Nat
  answered : Bool

def floor (p : Policy) (w : Wait) : Nat :=
  if p = .stock ∨ w.answered = false then 100000000 else 300000000

def ahead (p : Policy) (mine other : Wait) : Bool :=
  decide (mine.ns < other.ns ∧ (p ≠ .ranked ∨ floor p other ≤ other.ns))

-- Only the ranked variant changes which older waits count against me.
-- The share still uses every waiting slot, including the current one.
def selected (p : Policy) (mine : Wait) (others : List Wait) : Prop :=
  floor p mine ≤ mine.ns ∧
    (others.filter (ahead p mine)).length < max 1 ((others.length + 1) / 8)

-- Six active slots and these two waiting slots give a share of one.
-- The younger silent peer reaches 100 ms while the older answered peer
-- is still under 300 ms. The age-only change leaves both waiting.
theorem mixed (old young : Nat) (ready : 100000000 ≤ young)
    (older : young < old) (protectedAge : old < 300000000) :
    let a : Wait := ⟨old, true⟩
    let b : Wait := ⟨young, false⟩
    selected .stock a [b] ∧ ¬ selected .stock b [a] ∧
    ¬ selected .age a [b] ∧ ¬ selected .age b [a] ∧
    ¬ selected .ranked a [b] ∧ selected .ranked b [a] := by
  simp [selected, ahead, floor, older, ready, Nat.not_le.mpr protectedAge]
  omega

-- This comparison also covers larger groups and ties. Only the answered
-- waits must reach 300 ms. Silent waits can have any age.
theorem agree (p : Policy) (mine : Wait) (others : List Wait)
    (h : ∀ w ∈ mine :: others, w.answered = false ∨ 300000000 ≤ w.ns) :
    selected p mine others ↔ selected .stock mine others := by
  have same : (floor p mine ≤ mine.ns) ↔ 100000000 ≤ mine.ns := by
    rcases h mine (by simp) with silent | old
    · simp [floor, silent]
    · unfold floor
      split <;> omega
  by_cases ready : 100000000 ≤ mine.ns
  case neg => simp [selected, same, ready, show floor .stock mine = 100000000 by rfl]
  have ranks : others.filter (ahead p mine) = others.filter (ahead .stock mine) := by
    apply List.filter_congr
    intro w hw
    rcases h w (by simp [hw]) with silent | old
    · simp [ahead, floor, silent]
      omega
    · simp [ahead, floor]
      split <;> omega
  simp only [selected, same, ranks, show floor .stock mine = 100000000 by rfl]

theorem allSilent (p : Policy) (mine : Wait) (others : List Wait)
    (h : ∀ w ∈ mine :: others, w.answered = false) :
    selected p mine others ↔ selected .stock mine others :=
  agree p mine others fun w hw => Or.inl (h w hw)

theorem atFloor (p : Policy) (mine : Wait) (others : List Wait)
    (h : ∀ w ∈ mine :: others, 300000000 ≤ w.ns) :
    selected p mine others ↔ selected .stock mine others :=
  agree p mine others fun w hw => Or.inr (h w hw)

#print axioms mixed
#print axioms agree
#print axioms allSilent
#print axioms atFloor
end Grace
