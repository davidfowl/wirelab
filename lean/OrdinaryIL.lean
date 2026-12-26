import OrdinaryBytes
import LocalIL

namespace OrdinaryIL
open OrdinaryBytes

-- With the Status result on the stack, store and reload the same local, compare to a nonnegative short constant, then either
-- jump over the eleven-byte throw block or construct the exception.
def throws (reply : Nat) : Option Bool :=
  if constant < 128 &&
     code == LocalIL.stloc status ++ LocalIL.ldloc status ++
       [0x1f,constant,0x33,11,0x72] ++ message ++ [0x73] ++ error ++ [0x7a]
  then some (reply == constant) else none

theorem refusal : throws 101 = some true := by rfl

theorem precise (reply : Nat) : throws reply = some true ↔ reply = 101 := by
  change some (reply == 101) = some true ↔ _
  simp

#print axioms refusal
#print axioms precise
end OrdinaryIL
