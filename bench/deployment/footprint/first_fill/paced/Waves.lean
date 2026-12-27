import Std

namespace Waves

-- One client clock. The previous wave must finish before the next release.
-- Nat subtraction clips at zero. Neither component identifies a server delay.
def inherited (due previousEnd : Nat) := previousEnd - due
def residual (due previousEnd release : Nat) := release - max due previousEnd

theorem splitLag (due previousEnd release : Nat)
    (scheduled : due ≤ release) (joined : previousEnd ≤ release) :
    release - due = inherited due previousEnd + residual due previousEnd release := by
  unfold inherited residual
  rcases Nat.le_total due previousEnd with h | h
  · rw [Nat.max_eq_right h]
    omega
  · rw [Nat.max_eq_left h]
    omega

def late (due finish period : Nat) := decide (due + period < finish)

theorem overrun (due release finish period : Nat)
    (scheduled : due ≤ release) (ordered : release < finish) :
    late due finish period = true ↔ period < (release - due) + (finish - release) := by
  unfold late
  rw [decide_eq_true_eq]
  omega

-- A wave ending at 11 ns passes 1 ns of delay to the next wave, even
-- with immediate release. A 10 ns span fits the period but misses the target.
#guard late 0 11 10
#guard inherited 10 11 == 1 && residual 10 11 11 == 0
#guard 21 - 11 == 10 && late 10 21 10
#guard !late 10 20 10

end Waves

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let some [due, previousEnd, release, finish, period] := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "expected due previousEnd release finish period")
    if release < due ∨ release < previousEnd ∨ finish ≤ release ∨ period = 0 then
      throw (IO.userError "invalid wave clocks or period")
    IO.println s!"{Waves.inherited due previousEnd} {Waves.residual due previousEnd release} {Waves.late due finish period}"
