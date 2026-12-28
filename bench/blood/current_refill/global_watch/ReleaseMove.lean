import Std

-- One history-lock transition on a decoded global slot. Ignore epoch
-- here: a nonmatching departure still advances the directory epoch.
def record (claim : Option Nat) (slot previous stamp : Nat) : Option Nat × Nat :=
  if claim = some slot then (none, max previous stamp) else (claim, previous)

theorem unrelated (claim : Option Nat) (slot previous stamp : Nat)
    (h : claim ≠ some slot) :
    record claim slot previous stamp = (claim, previous) := by
  simp [record, h]

theorem monotone (slot previous stamp gate : Nat) :
    let r := record (some slot) slot previous stamp
    r.1 = none ∧ previous ≤ r.2 ∧ stamp ≤ r.2 ∧
    gate ≤ max gate r.2 ∧ r.2 ≤ max gate r.2 := by
  simp [record]
  omega

def blocks (since moved now floor : Nat) : Prop :=
  moved ≠ 0 ∧ moved ≥ since ∧ now - since < floor

-- The caller may sample now before acquiring the gate. Only the
-- already-checked candidate condition since ≤ now is needed here.
theorem intervening (slot previous offer since stamp now : Nat)
    (a : offer < since) (b : since ≤ stamp) (c : since ≤ now)
    (young : now < since + 925000000) :
    let r := record (some slot) slot previous stamp
    ¬blocks since offer now 925000000 ∧ blocks since (max offer r.2) now 925000000 := by
  simp only [record, if_true, blocks]
  omega

-- Age gates only. Passing them does not confer a retirement right.
theorem boundaries (since moved now : Nat) (s : 0 < since)
    (covered : since ≤ moved) (checked : since ≤ now) :
    (¬blocks since moved now 925000000 ↔ since + 925000000 ≤ now) ∧
    (¬blocks since moved now (925000000 + 50000000) ↔ since + 975000000 ≤ now) := by
  unfold blocks
  omega

-- Witness the age decision at an actual first notice. Compare against
-- the same stamp with a lower bound on matching release, holding all
-- other times fixed. There is no prediction of the next live schedule.
instance (s m t f : Nat) : Decidable (blocks s m t f) := by
  unfold blocks
  infer_instance

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [since, moved, closing, notice, confirm] := arg.splitOn "," |>.mapM String.toNat?
      | throw (IO.userError "expected five clocks")
    if !(0 < moved && 0 < since && since ≤ closing && closing ≤ notice &&
         notice + 50000000 ≤ confirm) then
      throw (IO.userError "clock order")
    if blocks since moved notice 925000000 ∨ blocks since moved confirm 975000000 then
      throw (IO.userError "premature election")
    if blocks since (max moved closing) notice 925000000 then
      IO.println "protected"
    else
      IO.println "eligible"
