import Std

namespace Relay

-- The donor's quick-poll count includes the job it takes for itself.
def initial (ready : Nat) := min (ready / 8) 4

def relayBudget (budget remaining : Nat) := min (budget - 1) (remaining / 8)

theorem zero (budget remaining : Nat) :
    relayBudget budget remaining = 0 ↔ budget ≤ 1 ∨ remaining < 8 := by
  unfold relayBudget
  omega

theorem successor (budget remaining : Nat) (positive : 0 < budget) :
    relayBudget budget remaining < budget ∧
    8 * relayBudget budget remaining ≤ remaining := by
  unfold relayBudget
  omega

-- One donor publication and its descendants. Each node makes one
-- send attempt. A failed send ends the chain. An accepted message
-- permits up to eight pop attempts, even if cancelled before its first.
-- Only the first successful pop can sponsor one child. Its snapshot
-- may come from any later batch, with no bound from the original poll.
inductive Chain : Nat → Nat → Nat → Nat → Nat → Prop where
  | stop : Chain 0 0 0 0 0
  | refused {b} (positive : 0 < b) : Chain b 1 0 0 0
  | accepted {b sends received attempts jobs tries hits} (remaining : Nat)
      (positive : 0 < b) (limit : tries ≤ 8) (popped : hits ≤ tries)
      (tail : Chain (if hits = 0 then 0 else relayBudget b remaining)
        sends received attempts jobs) :
      Chain b (sends + 1) (received + 1) (attempts + tries) (jobs + hits)

theorem bounds {b sends received attempts jobs : Nat}
    (chain : Chain b sends received attempts jobs) :
    received ≤ sends ∧ sends ≤ b ∧ jobs ≤ attempts ∧ attempts ≤ 8 * received := by
  induction chain with
  | stop => decide
  | refused => omega
  | accepted remaining positive limit popped tail ih =>
    have smaller := successor _ remaining positive
    split at ih <;> omega

theorem perPublication {ready sends received attempts jobs : Nat}
    (chain : Chain (initial ready) sends received attempts jobs) :
    received ≤ sends ∧ sends ≤ 4 ∧ jobs ≤ attempts ∧
    attempts ≤ 32 ∧ attempts ≤ ready := by
  have h := bounds chain
  unfold initial at h
  omega

end Relay

def main : IO Unit := do
  for b in [:5] do
    for n in [:34] do
      IO.println s!"{b} {n} {Relay.relayBudget b n}"
