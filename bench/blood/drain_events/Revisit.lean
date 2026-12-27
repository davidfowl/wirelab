import Std

namespace Revisit

def nextLook (now cutoff : Nat) : Nat := min cutoff (now + 10000000)

theorem requested (now cutoff : Nat) (live : now < cutoff)
    (fits : cutoff < 2^64) :
    now < nextLook now cutoff ∧ nextLook now cutoff ≤ cutoff ∧
    nextLook now cutoff < 2^64 ∧ nextLook now cutoff ≤ now + 10000000 := by
  unfold nextLook
  omega

-- The addition in Blood is evaluated only in the second branch.
theorem branch (now cutoff : Nat) (live : now < cutoff)
    (remaining : 10000000 < cutoff - now) (fits : cutoff < 2^64) :
    now + 10000000 < 2^64 ∧ nextLook now cutoff = now + 10000000 := by
  unfold nextLook
  omega

-- On the full-listener path an absent predecessor must still block
-- a successor, even if the drain lookup finds nothing.
def grant (now mark cutoff drain : Nat) (absent : Bool) : Bool :=
  decide (now ≥ cutoff) || (!(decide (now < mark) && absent) && decide (now ≥ drain))

theorem waits (now mark cutoff drain : Nat) (live : now < cutoff)
    (clipped : cutoff ≤ mark) : grant now mark cutoff drain true = false := by
  have before : now < mark := by omega
  have active : ¬ now ≥ cutoff := by omega
  simp [grant, before, active]

example : grant 10 10 60 0 true = true := by decide
example : grant 20 20 20 0 true = true := by decide

end Revisit

def main : IO Unit := do
  for n in [0, 140000000000000, 2^64 - 35000001] do
    for d in [0,1,9999999,10000000,10000001,35000000] do
      IO.println s!"{n} {n+d} {Revisit.nextLook n (n+d)}"
