import UpgradeFields

namespace UpgradeControl
open UpgradeFields

-- This weaker contract checks each field in isolation.
def Fresh (read : Reader) : Prop :=
  ∀ want line, read want (.noneYet, 16) line =
    (parts 44 line).foldlM (advance want) (.noneYet, 16)

def reset : Reader := fun want s line =>
  (parts 44 line).foldlM (advance want) (s.1, 16)

theorem fresh : Fresh reset := by intro want line; rfl

-- "Upgrade: ,,,,,,," followed by nine commas then "chat/Ab".
-- The first line costs eight slots, since it ends with an empty element.
def chat : Protocol := ⟨[99,104,97,116], some [65,98]⟩
def first : StrictLine.Bytes := List.replicate 7 44
def last : StrictLine.Bytes := List.replicate 9 44 ++ [99,104,97,116,47,65,98]

theorem split :
    parse reset chat 16 [first, last] = some (.onlyMatch, 7) ∧
    parse reset chat 16 [first ++ 44 :: last] = none := by decide

theorem rejected : ¬ Refines reset := by
  intro h
  have eq := combine h chat 16 [] [] first last
  change parse reset chat 16 [first, last] = parse reset chat 16 [first ++ 44 :: last] at eq
  rw [split.1, split.2] at eq
  contradiction

#print axioms fresh
#print axioms split
#print axioms rejected
end UpgradeControl
