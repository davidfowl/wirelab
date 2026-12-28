import Std

-- At service the waiter consumes one slot. Each protected request still
-- owns a distinct slot until at least its first possible suffix.
theorem blocked (capacity occupied service verified release deadline : Nat)
    (full : service < release → capacity ≤ occupied)
    (cap : occupied + 1 ≤ capacity)
    (order : service ≤ verified) (held : deadline ≤ release) :
    ¬ verified < deadline := by
  intro early
  have := full (by omega)
  omega

-- Earliest possible service in this pair of histories. This lower
-- bound does not predict the actual costs of retirement or scheduling.
def possible (partialHead : Bool) (release verified : Nat) : Bool :=
  !partialHead || decide (release ≤ verified)

theorem necessary (partialHead : Bool) (release verified occupied service : Nat)
    (full : partialHead = true → service < release → 8 ≤ occupied)
    (cap : occupied + 1 ≤ 8) (order : service ≤ verified) :
    possible partialHead release verified = true := by
  cases partialHead with
  | false => rfl
  | true =>
    have h := blocked 8 occupied service verified release release (full rfl) cap order (Nat.le_refl _)
    simp [possible, Nat.le_of_not_lt h]

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [partialHead, minimum, release, verified] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected partialHead,minimum,release,verified")
    unless partialHead ≤ 1 && (minimum == 925000000 || minimum == 1050000000) &&
      (if partialHead == 1 then release ≥ minimum else release == 0) do
      throw (IO.userError "schedule")
    unless possible (partialHead == 1) release verified do
      throw (IO.userError "early service")
    IO.println (verified < 1000000000 : Bool)
