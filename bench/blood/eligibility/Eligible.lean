import Std

namespace Eligible

-- All times in nanoseconds. NEVER is the absence of an idle owner.
def never : Nat := 2^64 - 1
def interval : Nat := 100000000

def eligible (since moved : Nat) :=
  if moved = 0 ∨ moved < since then since + interval
  else max (since + 600000000) (moved + 400000000)

def target (since moved first : Nat) := max (eligible since moved) (first + interval)

def due (now since moved first : Nat) :=
  let ordinary := now + interval
  let next := target since moved first
  if since ≠ never ∧ now < next ∧ next < ordinary then next else ordinary

def patience (now moved : Nat) :=
  if moved ≠ 0 ∧ now < moved + interval then 1000000000 else interval

-- Match the dynamic idle minimum and the watcher's protected_wait, with
-- its separate future-move guard. This says nothing about demand.
theorem ready (now since moved : Nat) :
    eligible since moved ≤ now ↔
      since + patience now moved ≤ now ∧
        (moved = 0 ∨ moved < since ∨
          ¬(now - since < 600000000 ∨ now < moved ∨ now - moved < 400000000)) := by
  unfold eligible patience interval
  split <;> split <;> omega

theorem bounded (now since moved first : Nat) :
    now < due now since moved first ∧ due now since moved first ≤ now + interval := by
  unfold due interval
  dsimp
  split <;> omega

theorem accelerated (now since moved first : Nat) :
    due now since moved first < now + interval ↔
    since ≠ never ∧ now < target since moved first ∧ target since moved first < now + interval := by
  unfold due
  dsimp
  split <;> omega

-- With a fixed owner and move, no earlier scan can satisfy both gates.
theorem earliest (now since moved first t : Nat)
    (early : due now since moved first < now + interval) :
    due now since moved first ≤ t ↔
      eligible since moved ≤ t ∧ first + interval ≤ t := by
  rw [accelerated] at early
  unfold due
  dsimp
  rw [if_pos early]
  unfold target
  omega

end Eligible

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [now, since, moved, first] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected now,since,moved,first")
    unless [now, since, moved, first].all (· ≤ Eligible.never) do
      throw (IO.userError "expected unsigned 64-bit samples")
    IO.println (Eligible.due now since moved first)
