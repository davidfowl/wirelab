import Std

namespace Protect

def veto (mode since moved now : Nat) : Bool :=
  decide (mode ≠ 0 ∧ moved ≠ 0 ∧ since ≤ moved ∧
    (now < since + 600000000 ∨ (mode = 2 ∧ now < moved + 400000000)))

theorem covers (since moved now : Nat) (positive : 0 < moved) (old : since ≤ moved)
    (recent : now < moved + 400000000) : veto 2 since moved now = true := by
  simp [veto]
  omega

theorem bounded (mode since moved now : Nat)
    (old : moved + 600000000 ≤ now) : veto mode since moved now = false := by
  simp [veto]
  omega

theorem protectsEarlier (since moved now : Nat)
    (old : veto 1 since moved now = true) : veto 2 since moved now = true := by
  simp [veto] at *
  omega

-- Fixed last handover. The caller must establish these three
-- scheduler and service bounds before applying the deadline.
theorem budget (queued moved scan recheck receipt : Nat)
    (initial : moved ≤ queued) (first : scan ≤ moved + 700000000)
    (grace : scan + 50000000 ≤ recheck)
    (tail : recheck - (scan + 50000000) + (receipt - recheck) < 250000000) :
    receipt < queued + 1000000000 := by
  omega

-- Only strict inequalities can put a completed retirement on one
-- side of the client's attempted reuse. Overlap stays undecided.
def order (target send before after : Nat) : Nat :=
  if after < target then 1 else if target < before ∧ after < send then 2 else 0

theorem afterTarget (target send before after instant : Nat)
    (result : order target send before after = 2)
    (lo : before ≤ instant) (hi : instant ≤ after) :
    target < instant ∧ instant < send := by
  unfold order at result
  split at result
  · contradiction
  · split at result <;> omega

end Protect

def main (args : List String) : IO Unit := do
  for line in args do
    let [kind, a, b, c, d] := (line.splitOn ",").map String.toNat!
      | throw (IO.userError "expected five arguments")
    if kind == 0 then
      IO.println (if Protect.veto a b c d then 1 else 0)
    else
      IO.println (Protect.order a b c d)
