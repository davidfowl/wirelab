import SwitchIL
import ConnectPolicy
import ConnectCloseBytes

namespace ConnectCloseIL
open ConnectCloseBytes

-- The CONNECT path reaches the same SetResult as the checked Upgrade
-- leave. Its long branch spans the framing check and the 46-byte selector.
def recognized : Bool :=
  SwitchBytes.distance < 128 &&
  code ==
    [0x02,0x7b] ++ SwitchBytes.connect ++ [0x2c,31] ++
    [0x02,0x7b] ++ SwitchBytes.status ++ [0x20,200,0,0,0,0x32,15] ++
    [0x02,0x7b] ++ SwitchBytes.status ++ [0x20,44,1,0,0,0xfe,4,0x2b,4] ++
    [0x16,0x2b,1,0x16,0x0d] ++
    [0x02,0x7c] ++ SwitchBytes.slot ++ [0x7b] ++ closing ++ [0x2c,21] ++
    [0x09,0x02,0x7b] ++ allow ++ [0x5f,0x2d,11] ++
    [0x72] ++ closeError ++ [0x73] ++ ctor ++ [0x7a] ++
    [0x09,0x2c,5,0xdd,19 + 46 + SwitchBytes.distance,0,0,0] ++
    [0x02,0x7b] ++ framed ++ [0x2c,11,0x72] ++ frameError ++ [0x73] ++ ctor ++ [0x7a]

theorem shape : recognized = true := by rfl

-- Interpretation of this one CIL shape for a parsed, nonnegative Int32
-- status. False includes falling through to interim or refusal handling.
def accepts : ConnectPolicy.Decision := fun t s c a n k f =>
  if !recognized then false
  else
    let tunnel := if !t then false else if s < 200 then false else decide (s < 300)
    if c && !(tunnel && a) then false
    else if tunnel then true
    else if f then false
    else decide (SwitchIL.execute t s k n = some true)

theorem effective : ConnectPolicy.Matches accepts := by
  intro t s c a n k f
  unfold accepts
  cases t <;> cases c <;> cases a <;> cases f <;>
    simp [shape, SwitchIL.exitIff, and_comm, and_left_comm, and_assoc] <;>
    (try split) <;> omega

def ownerAgreement := ConnectPolicy.switchOwner effective

#print axioms shape
#print axioms effective
#print axioms ownerAgreement
end ConnectCloseIL
