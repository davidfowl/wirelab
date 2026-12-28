import Std

-- Follow one parked guard through the SeqCst order. For a persistent
-- publication, either the recheck observes it or the publisher's
-- exchange comes after arming. Other publishers can already owe a wake.
theorem handshake (arm check publish exchange : Nat)
    (before : arm < check) (after : publish < exchange) :
    publish ≤ check ∨ arm < exchange := by omega

-- Apply the same order to the two separate checks. A closure or
-- a publication can make a wait unnecessary, otherwise the relevant
-- notifier runs after arming. The sticky wake is a runtime assumption.
theorem both (arm stamp stop publish exchange close ring : Nat)
    (before : arm < stamp) (ordered : stamp < stop)
    (writer : publish < exchange) (shutdown : close < ring) :
    (publish ≤ stamp ∨ close ≤ stop) ∨ (arm < exchange ∧ arm < ring) := by
  have := handshake arm stamp publish exchange before writer
  have := handshake arm stop close ring (Nat.lt_trans before ordered) shutdown
  omega

def guardStep (stamp now : Nat) : Nat :=
  if stamp = 0 then 0 else if now ≥ stamp + 1000000 then 2 else 1

-- The fixed host can omit the clock sample when the observed stamp is
-- zero. It must still publish sleep and recheck both conditions.
theorem skipEmptyClock (stamp now : Nat) :
    guardStep stamp (if stamp = 0 then 0 else now) = guardStep stamp now := by
  by_cases h : stamp = 0 <;> simp [guardStep, h]

theorem timer (stamp now : Nat) :
    guardStep stamp now = 1 ↔ stamp ≠ 0 ∧ now < stamp + 1000000 := by
  unfold guardStep
  split
  · omega
  · split <;> omega

def main : IO Unit := do
  for stamp in [0, 1, 1000000] do
    for now in [stamp, stamp + 999999, stamp + 1000000, stamp + 1000001] do
      IO.println s!"{stamp} {now} {guardStep stamp now}"
