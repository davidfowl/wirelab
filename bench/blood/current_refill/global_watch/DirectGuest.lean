import Std

-- The local worker took one guest. Each earlier attempt removed
-- either one (accepted) or zero (refused). A new attempt can pop.
theorem hasGuest (ready offset accepted : Nat)
    (hk : offset < min 4 (ready / 8)) (ha : accepted ≤ offset) :
    0 < ready - 1 - accepted := by omega

-- Each attempt partitions the original batch into local, accepted,
-- and still due. Refusal leaves the top in place for the next attempt.
def next (accepted : Nat) (ok : Bool) := if ok then accepted + 1 else accepted

theorem conserved (ready offset accepted : Nat) (ok : Bool)
    (hk : offset < min 4 (ready / 8)) (ha : accepted ≤ offset) :
    next accepted ok ≤ offset + 1 ∧
    1 + next accepted ok + (ready - 1 - next accepted ok) = ready := by
  have := hasGuest ready offset accepted hk ha
  cases ok <;> simp [next] <;> omega

-- Room three, 32 ready. Local took 32, seats 1..31 remain.
def main : IO Unit := do
  for mask in [:16] do
    let mut accepted := 0
    let mut seats := #[]
    for offset in [:4] do
      let ok := mask.testBit offset
      seats := seats.push (if ok then 31 - accepted else 0)
      accepted := next accepted ok
    IO.println (String.intercalate " " ((seats.push (31 - accepted)).toList.map toString))
