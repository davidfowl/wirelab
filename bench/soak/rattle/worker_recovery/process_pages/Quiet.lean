-- The non-main task total in one interval, after excluding readiness.
-- Assume all other reads are precisely the active requests and settlement.
def polls (received planned : Nat) := (received - planned) / 50

theorem recover (received planned count : Nat)
    (h : received = planned + 50 * count) :
    polls received planned = count := by
  unfold polls
  omega

-- Starting when a /free response is complete, run.quiet sleeps at
-- least 300 ms after that reply and after each subsequent reply.
-- Assume a lower bound on each sleep and nonnegative intervening time.
inductive Remainder : Nat → Nat → Prop
  | last (time : Nat) (h : 300 ≤ time) : Remainder 0 time
  | earlier (rest : Remainder n t) (wait : Nat) (h : 300 ≤ wait) :
      Remainder (n + 1) (t + wait)

theorem elapsed (h : Remainder later total) :
    300 * (later + 1) ≤ total := by
  induction h with
  | last => omega
  | earlier _ _ _ ih => omega

theorem recent (h : Remainder later total) (inside : total < 500) :
    later = 0 := by
  have := elapsed h
  omega

-- Even the last reply need not be within 500 ms. A long sleep
-- or a slow settlement can leave all probe replies outside it.
example : Remainder 0 300 ∧ Remainder 0 600 :=
  ⟨.last 300 (by decide), .last 600 (by decide)⟩

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [received, planned, width] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected received,planned,width")
    let n := polls received planned
    unless width == 50 && n > 0 && received == planned + 50*n do
      throw (IO.userError "incomplete byte accounting")
    IO.println s!"{n} {300*n} {n-1}"
