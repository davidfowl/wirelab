import UpgradeIL
import SwitchBytes
import LocalIL

namespace SwitchIL
open SwitchBytes

-- Restricted straight-line CIL. Each short conditional consumes its
-- operands and jumps to the common continuation immediately after ret.
-- The successful ret completes the task that AcceptSwitch returned.
def recognized : Bool :=
  getter == [0x02,0x7b] ++ protocols ++ [0x17,0xfe,0x01,0x2a] &&
  code == LocalIL.ldarg connect ++ [0x2d,23] ++
          LocalIL.ldloc status ++ [0x1f,101,0x33,18] ++
          LocalIL.ldloca slot ++ [0x28] ++ selected ++ [0x2c,9] ++
          LocalIL.ldloc slot ++ [0x7b] ++ nominated ++ [0x2c,1,0x2a]

theorem shape : recognized = true := by rfl

-- None means unsupported bytes. False means reaching the next HTTP test.
def execute (tunnel : Bool) (reply state : Nat) (option : Bool) : Option Bool :=
  if !recognized then none
  else if tunnel then some false
  else if reply != 101 then some false
  else if !(state == 1) then some false
  else if !option then some false
  else some true

theorem exitIff (tunnel : Bool) (reply state : Nat) (option : Bool) :
    execute tunnel reply state option = some true ↔
    tunnel = false ∧ reply = 101 ∧ state = 1 ∧ option = true := by
  cases tunnel <;> cases option <;> by_cases h : reply = 101 <;>
    by_cases s : state = 1 <;> simp [execute,shape,h,s]

theorem selection (lines : List (List Upgrade.Item)) (tunnel option : Bool)
    (reply state : Nat) (stored : UpgradeIL.scan 0 lines.flatten = some state) :
    execute tunnel reply state option = some true ↔
    tunnel = false ∧ reply = 101 ∧ Upgrade.values lines.flatten = [true] ∧ option = true := by
  rw [exitIff, ← UpgradeIL.singleIff, stored, Option.some.injEq]

#print axioms shape
#print axioms exitIff
#print axioms selection
end SwitchIL
