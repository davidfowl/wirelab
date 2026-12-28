import Std

-- guard_open in room.blood. Monotonic nanoseconds, assuming the native
-- u64 additions since + WATCH_NS do not overflow. A successful offer_watch
-- changes since by compare_exchange and guard_open sets offered to the
-- same clock sample. A timestamp triple alone cannot establish that success.
def due (since now : Nat) : Bool :=
  since != 0 && now ≥ since + 1000000

def timing (published offered retry : Nat) : Bool :=
  due published offered && due offered retry

theorem minimumElapsed (published offered retry : Nat)
    (ok : timing published offered retry) :
    0 < published ∧ published < offered ∧ offered < retry ∧
    2000000 ≤ retry - published := by
  simp [timing, due] at ok
  omega

-- The short-circuit test skips offer_watch even with a free worker.
-- This proves entry to take_up, not successful acquisition under a race.
def triesTakeUp (since offered now : Nat) (free offerSucceeded : Bool) : Bool :=
  due since now && !(since != offered && free && offerSucceeded)

theorem unchangedStamp (published offered retry since : Nat) (free offerSucceeded : Bool)
    (ok : timing published offered retry) (same : since = offered) :
    triesTakeUp since offered retry free offerSucceeded := by
  simp [timing] at ok
  simp [triesTakeUp, same, ok.2]

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [published, offered, retry] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected published,offered,retry in natural nanoseconds")
    IO.println (if timing published offered retry then 1 else 0)
