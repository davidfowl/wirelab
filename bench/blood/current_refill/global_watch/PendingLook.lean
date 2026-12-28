import Std

-- free is a signed estimate. A positive observation before claiming
-- need not be positive when fetch_sub runs. Ignore i64 overflow.
inductive Outcome where
  | queued | full | closed | owner | waiter

def finish (debited : Int) : Outcome → Int × Bool
  | .queued => (debited, true)
  | .full | .closed | .owner => (debited + 1, false)
  | .waiter => (debited, false)

def attempt (free : Int) (pending : Bool) (result : Outcome) : Int × Bool :=
  if pending then (free, true) else finish (free - 1) result

theorem suppressed (free : Int) (out : Outcome) :
    attempt free true out = (free, true) := rfl

-- Arbitrary interleaved changes to free survive both kinds of failure
-- and owner/teardown drain. The caller clears the bit after this refund.
theorem restored (free delta : Int) (out : Outcome)
    (h : out = .full ∨ out = .closed ∨ out = .owner) :
    finish (free - 1 + delta) out = (free + delta, false) := by
  rcases h with rfl | rfl | rfl <;> simp [finish] <;> omega

-- without_watch already incremented free, possibly after the debit.
theorem countedOnce (free delta : Int) :
    finish (free + 1 - 1 + delta) .waiter = (free + delta, false) ∧
    finish (free - 1 + delta + 1) .waiter = (free + delta, false) := by
  simp [finish] <;> omega

theorem queued (free : Int) :
    attempt free false .queued = (free - 1, true) := rfl

-- Columns: signed free, initial bit, outcome index, final free, final bit.
def main : IO Unit := do
  let cases : List Outcome := [.queued, .full, .closed, .owner, .waiter]
  for free in ([0, 1, 2, 4] : List Int) do
    for pending in [false, true] do
      for (out, index) in cases.zipIdx do
        let (after, bit) := attempt free pending out
        IO.println s!"{free} {pending.toNat} {index} {after} {bit.toNat}"
