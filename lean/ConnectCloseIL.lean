import SwitchIL
import ConnectPolicy
import ConnectCloseBytes

namespace ConnectCloseIL
open ConnectCloseBytes

-- A selected tunnel returns, like the checked Upgrade branch. Otherwise
-- the framing check falls into the selector that follows this block.
def recognized : Bool :=
  code ==
    LocalIL.ldarg SwitchBytes.connect ++ [0x2c,21] ++
    LocalIL.ldloc SwitchBytes.status ++ [0x20,200,0,0,0,0x32,10] ++
    LocalIL.ldloc SwitchBytes.status ++ [0x20,44,1,0,0,0xfe,4,0x2b,4] ++
    [0x16,0x2b,1,0x16] ++ LocalIL.stloc tunnel ++
    LocalIL.ldloc SwitchBytes.slot ++ [0x7b] ++ closing ++ [0x2c,18] ++
    LocalIL.ldloc tunnel ++ LocalIL.ldarg allow ++ [0x5f,0x2d,11] ++
    [0x72] ++ closeError ++ [0x73] ++ ctor ++ [0x7a] ++
    LocalIL.ldloc tunnel ++ [0x2c,1,0x2a] ++
    LocalIL.ldloc framed ++ [0x2c,11,0x72] ++ frameError ++ [0x73] ++ ctor ++ [0x7a]

theorem shape : recognized = true := by rfl

-- Interpretation of this one CIL shape for a parsed, nonnegative Int32
-- status. False includes falling through to interim or refusal handling.
def accepts : ConnectPolicy.Decision := fun t s c a n k f =>
  if !recognized then false
  else
    let accepted := if !t then false else if s < 200 then false else decide (s < 300)
    if c && !(accepted && a) then false
    else if accepted then true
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
