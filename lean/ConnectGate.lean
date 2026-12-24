import ConnectPolicy
import CloseClauses

namespace ConnectGate

theorem exact (t : Bool) (s : Nat) (c a : Bool) (r : Nat) :
    closeSpec t s c a r ↔ r = if ConnectPolicy.veto t s c a then 1 else 0 := by
  cases t <;> cases c <;> cases a <;> simp [closeSpec, ConnectPolicy.veto] <;>
    (try split) <;> omega

theorem agreement (impl : Bool → Nat → Bool → Bool → Nat)
    (verified : ∀ t s c a, closeSpec t s c a (impl t s c a))
    (t : Bool) (s : Nat) (c a : Bool) :
    (impl t s c a == 1) = ConnectPolicy.veto t s c a := by
  rw [(exact ..).mp (verified t s c a)]
  cases ConnectPolicy.veto t s c a <;> decide

#print axioms exact
#print axioms agreement
end ConnectGate
