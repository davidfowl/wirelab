import Window

namespace Floor
open Window

-- Nanoseconds. The minimum applies even when no handover has occurred.
def minimum : Nat := 600_000_000
def wait (now moved : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet else minimum

theorem branch (now moved : Nat) :
    wait now moved = max (baseline now moved) minimum := by
  unfold wait baseline crowd quiet minimum
  split <;> omega

theorem lower (now moved : Nat) : minimum ≤ wait now moved := by
  rw [branch]
  omega

-- On a common clock, delivery of the next bytes before the floor rules
-- out timing eligibility through arrival. This does not prove a read.
theorem arrival (mine receipt delay late network arrived : Nat)
    (delivery : arrived ≤ receipt + delay + late + network)
    (budget : receipt - mine + delay + late + network < minimum) :
    arrived < mine + minimum ∧
    ∀ now moved, now ≤ arrived → now - mine < wait now moved := by
  constructor
  · omega
  · intro now moved before
    have := lower now moved
    omega

-- Even at 550 ms the receipt offset, wake lateness and network delay
-- can together consume just under 50 ms. Scheduled sleep alone says less.
theorem margin (mine receipt delay late network : Nat) (pause : delay ≤ 550_000_000)
    (slack : receipt - mine + late + network < 50_000_000) :
    receipt - mine + delay + late + network < minimum := by
  unfold minimum
  omega

-- Assume an incumbent already idle at client start. Both scans must
-- qualify on all other grounds. Charge oversleep and dispatch to the
-- lags and include the whole checked response in reply.
theorem budget (mine start first second finish ma mb lagA lagB reply : Nat)
    (idle : mine ≤ start) (ready : max start (mine + minimum) ≤ first)
    (order : first ≤ second) (oldA : ma = 0 ∨ ma + crowd ≤ first)
    (oldB : mb = 0 ∨ mb + crowd ≤ second)
    (pollA : first ≤ max start (mine + minimum) + crowd + lagA)
    (pollB : second ≤ first + 50_000_000 + lagB) (served : finish ≤ second + reply)
    (slack : lagA + lagB + reply < 250_000_000) :
    wait first ma ≤ first - mine ∧ wait second mb ≤ second - mine ∧
    finish < start + quiet := by
  unfold wait minimum crowd quiet at *
  repeat' split
  all_goals omega

def check : List Nat → IO Unit
  | [] => pure ()
  | mine :: now :: moved :: rest => do
    unless 0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧ moved + crowd < 2^64 do
      throw (IO.userError s!"invalid timestamps {mine} {now} {moved}")
    IO.println s!"{baseline now moved} {wait now moved}"
    check rest
  | _ => throw (IO.userError "expected mine now moved")

end Floor

-- Import Window up to its standalone main. Print current and floor
-- thresholds for each triple, including samples too early to select.
def main (args : List String) : IO Unit := do
  let some stamps := args.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  if stamps.isEmpty then throw (IO.userError "expected mine now moved")
  Floor.check stamps
