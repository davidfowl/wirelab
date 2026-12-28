import Std

namespace PrefixMirror

inductive Entry where
  | vacant | unavailable | idle (since : Nat)
  deriving DecidableEq

-- A fresh socket never has a prefix. Every other sit starts with
-- the worker owning the seat. Its mirror already says unavailable.
def sit (old : Entry) (hasHead blocked : Bool) (since : Nat) : Entry :=
  if hasHead then old else if blocked then .unavailable else .idle since

def original (hasHead blocked : Bool) (since : Nat) : Entry :=
  if hasHead || blocked then .unavailable else .idle since

theorem sameSit (old : Entry) (hasHead blocked : Bool) (since : Nat)
    (owned : hasHead = true → old = .unavailable) :
    sit old hasHead blocked since = original hasHead blocked since := by
  cases hasHead <;> simp_all [sit, original]

def stand (old : Entry) (hasHead : Bool) : Entry :=
  if hasHead then old else .unavailable

theorem sameStand (old : Entry) (hasHead blocked : Bool) (since : Nat)
    (owned : hasHead = true → old = .unavailable) :
    stand (sit old hasHead blocked since) hasHead = .unavailable := by
  rw [sameSit old hasHead blocked since owned]
  cases hasHead <;> simp [stand, original]

-- The empty-head premise on a fresh accept is necessary.
example : sit .vacant true false 1 ≠ original true false 1 := by decide

end PrefixMirror
