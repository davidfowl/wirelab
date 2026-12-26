import Std

namespace Window

-- Nanoseconds. Compare the same sample of moved in all three rules.
-- The worker can load a newer stamp after reading now.
def crowd : Nat := 100_000_000
def window : Nat := 700_000_000
def quiet : Nat := 1_000_000_000

def baseline (now moved : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet else crowd

def trial (mine now moved : Nat) : Nat :=
  if 0 < mine ∧ mine ≤ moved then quiet else baseline now moved

def threshold (mine now moved : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet
  else if mine ≤ moved then window else crowd

theorem bracket (mine now moved : Nat) (active : 0 < mine) :
    baseline now moved ≤ threshold mine now moved ∧
    threshold mine now moved ≤ trial mine now moved := by
  unfold trial baseline threshold crowd window quiet
  repeat' split
  all_goals omega

-- The recent-move override ends exactly 100 ms after the observed move.
theorem expiry (mine moved : Nat) (active : 0 < mine) (during : mine ≤ moved) :
    threshold mine (moved + crowd - 1) moved = quiet ∧
    threshold mine (moved + crowd) moved = window := by
  unfold threshold crowd
  repeat' split
  all_goals omega

-- No progress during this idle interval, including moved = 0. Even a
-- recent earlier move ages out by the first eligible instant.
theorem noProgress (mine now moved : Nat) (prior : moved < mine) :
    threshold mine now moved ≤ now - mine ↔ mine + crowd ≤ now := by
  unfold threshold crowd quiet
  repeat' split
  all_goals omega

-- With progress, the worker can qualify at 700 ms if the observed move
-- is old enough. At exactly one second even a recent move permits it.
theorem eligible (mine now moved : Nat) (active : 0 < mine) (during : mine ≤ moved) :
    threshold mine now moved ≤ now - mine ↔
    mine + quiet ≤ now ∨ (mine + window ≤ now ∧ moved + crowd ≤ now) := by
  unfold threshold crowd window quiet
  repeat' split
  all_goals omega

-- Conditional budget for the queued client's entire checked reply. The
-- worker is already idle when timing begins. Both polls must find the
-- slot eligible on all other grounds. Charge oversleep, scans, dispatch
-- and reply time to the three delays. Poll timeouts alone give no bound.
theorem budget (mine start first second finish ma mb delayA delayB reply : Nat)
    (idle : mine ≤ start) (ready : max start (mine + window) ≤ first) (order : first ≤ second)
    (oldA : ma + crowd ≤ first) (oldB : mb + crowd ≤ second)
    (pollA : first ≤ max start (mine + window) + crowd + delayA)
    (pollB : second ≤ first + 50_000_000 + delayB)
    (served : finish ≤ second + reply)
    (slack : delayA + delayB + reply < 150_000_000) :
    threshold mine first ma ≤ first - mine ∧
    threshold mine second mb ≤ second - mine ∧ finish < start + quiet := by
  unfold threshold crowd window quiet at *
  repeat' split
  all_goals omega

-- Validate clock domains and arithmetic, independent of eligibility.
def check : List Nat → IO Unit
  | [] => pure ()
  | mine :: now :: moved :: rest => do
    unless 0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧ moved + crowd < 2^64 do
      throw (IO.userError s!"invalid timestamps {mine} {now} {moved}")
    IO.println (threshold mine now moved)
    check rest
  | _ => throw (IO.userError "expected mine now moved")

end Window

-- lean --run Window.lean mine now moved ... prints one threshold per triple.
def main (args : List String) : IO Unit := do
  let some stamps := args.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  if stamps.isEmpty then throw (IO.userError "expected mine now moved")
  Window.check stamps
