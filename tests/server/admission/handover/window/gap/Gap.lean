import Window

namespace Gap
open Window

-- Compare the same samples in nanoseconds. The 100 ms override still
-- applies if the worker loads a move more recent than its clock sample.
def gap : Nat := 400_000_000
def wait (mine now moved : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet
  else if mine ≤ moved then min window (moved - mine + gap) else crowd

-- Blood only subtracts with moved >= mine, and caps before adding.
def blood (mine now moved : Nat) : Nat :=
  if moved ≠ 0 ∧ now < moved + crowd then quiet
  else if moved < mine then crowd
  else if moved - mine < 300_000_000 then moved - mine + gap else window

theorem same (mine now moved : Nat) : blood mine now moved = wait mine now moved := by
  unfold blood wait window gap
  repeat' split
  all_goals omega

theorem safeAdd (age : Nat) (small : age < 300_000_000) : age + gap < 2^64 := by
  unfold gap
  omega

theorem bracket (mine now moved : Nat) :
    baseline now moved ≤ wait mine now moved ∧ wait mine now moved ≤ threshold mine now moved := by
  unfold baseline wait threshold window gap crowd quiet
  repeat' split
  all_goals omega

theorem noProgress (mine now moved : Nat) (prior : moved < mine) :
    wait mine now moved = baseline now moved ∧
    (wait mine now moved ≤ now - mine ↔ mine + crowd ≤ now) := by
  have old := Window.noProgress mine now moved prior
  simp [wait, baseline, threshold, Nat.not_le.mpr prior] at old ⊢
  exact old

-- The recent override expires at 100 ms, even when the move was late.
theorem expiry (mine moved : Nat) (active : 0 < mine) (during : mine ≤ moved) :
    wait mine (moved + crowd - 1) moved = quiet ∧
    wait mine (moved + crowd) moved = min window (moved - mine + gap) := by
  unfold wait crowd
  repeat' split
  all_goals omega

-- Exactly when the new rule permits a selection that Window would delay.
-- The lower bound is inclusive, the 700 ms upper bound exclusive.
theorem earlier (mine now moved : Nat) :
    (wait mine now moved ≤ now - mine ∧ now - mine < threshold mine now moved) ↔
    mine ≤ moved ∧ moved + gap ≤ now ∧ now < mine + window := by
  unfold wait threshold gap crowd window quiet
  repeat' split
  all_goals omega

theorem afterGap (mine now moved : Nat) (during : mine ≤ moved) (aged : moved + gap ≤ now) :
    wait mine now moved ≤ now - mine := by
  have old : ¬ (moved ≠ 0 ∧ now < moved + crowd) := by
    unfold gap crowd at *
    omega
  unfold wait
  rw [if_neg old, if_pos during]
  omega

-- Both observations see the same move. If it follows client start,
-- its delay consumes part of the 450 ms available after the two polls.
-- Assume both non-timing checks succeed. Bound the first poll by 100 ms
-- after the later of arrival and 400 ms since the move, the second by
-- 50 ms. Charge all excess delay and the checked reply to the slack.
theorem budget (mine moved start first second finish lagA lagB reply : Nat)
    (during : mine ≤ moved)
    (ready : max start (moved + gap) ≤ first) (order : first ≤ second)
    (pollA : first ≤ max start (moved + gap) + crowd + lagA)
    (pollB : second ≤ first + 50_000_000 + lagB)
    (served : finish ≤ second + reply)
    (slack : max 0 (moved - start) + lagA + lagB + reply < 450_000_000) :
    wait mine first moved ≤ first - mine ∧ wait mine second moved ≤ second - mine ∧
    finish < start + quiet := by
  refine ⟨afterGap _ _ _ during (by omega), afterGap _ _ _ during (by omega), ?_⟩
  unfold gap crowd quiet at *
  omega

def check : List Nat → IO Unit
  | [] => pure ()
  | mine :: now :: moved :: rest => do
    unless 0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧ moved + crowd < 2^64 do
      throw (IO.userError s!"invalid timestamps {mine} {now} {moved}")
    IO.println s!"{baseline now moved} {wait mine now moved} {threshold mine now moved}"
    check rest
  | _ => throw (IO.userError "expected mine now moved")

end Gap

-- Import Window's declarations up to its standalone main. Output one
-- triple per input sample, in current, gap, window order.
def main (args : List String) : IO Unit := do
  let some stamps := args.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  if stamps.isEmpty then throw (IO.userError "expected mine now moved")
  Gap.check stamps
