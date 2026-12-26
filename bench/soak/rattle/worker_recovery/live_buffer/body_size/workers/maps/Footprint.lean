import Std

namespace Footprint

-- Virtual KiB only. The two unit sizes and unchanged baseline are hypotheses.
def residual (idle observed seen : Nat) : Int :=
  (observed : Int) - idle - 2052 * seen

theorem exactCounts (idle observed seen locals segments : Nat)
    (workers : seen ≤ 65) (bounded : locals ≤ 65)
    (only : observed = idle + 4 * locals + 2048 * segments) :
    residual idle observed seen = 0 ↔ locals = seen ∧ segments = seen := by
  unfold residual
  omega

-- One additional 4 KiB page outside the model can replace one local.
example : residual 0 (4 * 63 + 2048 * 64 + 4) 64 = 0 := by decide

#print axioms exactCounts

end Footprint

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [idle, observed, seen] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected idle,observed,seen")
    if seen > 65 then throw (IO.userError "worker count")
    IO.println s!"residual {Footprint.residual idle observed seen}"
