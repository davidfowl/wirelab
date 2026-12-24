import GuardBytes
import ReplyGuard
import Selector

namespace GuardIL
open ReplyGuard

theorem lookup (status : Nat) (sized coded : Bool) :
    Selector.execute GuardBytes.code GuardBytes.token GuardBytes.table
        (row status) (column sized coded) 0 = some (cell (row status) (column sized coded)) := by
  unfold row
  split <;> cases sized <;> cases coded <;> rfl

theorem correct (status : Nat) (sized coded : Bool) :
    Selector.execute GuardBytes.code GuardBytes.token GuardBytes.table
        (row status) (column sized coded) 0 = some 1 ↔ allowed status sized coded := by
  rw [lookup,Option.some.injEq,agreement]

end GuardIL
#print axioms GuardIL.lookup
#print axioms GuardIL.correct
