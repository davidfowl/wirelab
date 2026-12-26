import Std

namespace Cost

-- A process wins at the median when at least 13 of its 25 launches
-- lie below this same strict cutoff. All units are integer nanoseconds.
def cutoff (a b : Nat) := min a b - (max a b - min a b)

def needed (reply reader a b : Nat) : Option Nat :=
  if reader < cutoff a b then some (reply + 1 - cutoff a b) else none

theorem sensitivity (reply reader a b saved : Nat) :
    max reader (reply - saved) + (max a b - min a b) < min a b ↔
    ∃ n, needed reply reader a b = some n ∧ n ≤ saved := by
  unfold needed cutoff
  split <;> simp <;> omega

theorem noWin (a b : Nat) : cutoff a b = 0 ↔ 2 * min a b ≤ max a b := by
  unfold cutoff
  omega

end Cost

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [reply, reader, a, b] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected receipt,reader,two controls")
    IO.println (match Cost.needed reply reader a b with
                | none => "-"
                | some n => toString n)
