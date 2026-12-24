import ConnectLoads

namespace ConnectDestination
abbrev Bytes := List UInt8

-- Only the successful CONNECT branch of PrepareSwitch. The extractor
-- checks the selector, local assignment and call sites in the CIL.
def load (op : Nat) (proxy destination : Bytes) : Option Bytes :=
  match op with
  | 3 => some proxy         -- ldarg.1
  | 4 => some destination   -- ldarg.2
  | 6 => some destination   -- ldloc.0 after the null-protocol branch
  | _ => none

def pair (proxy destination : Bytes) :=
  (load lineOp proxy destination, load hostOp proxy destination)

def Correct := ∀ p d, pair p d = (some d, some d)

theorem indistinguishable (d : Bytes) :
    load 3 d d = load 6 d d := rfl

#print axioms indistinguishable
end ConnectDestination
