import Std

namespace Mixed

-- One connection, no pipelining. The next request is eligible when it
-- is due and the previous reply has been verified.
def parts (prior due sent verified : Nat) :=
  let eligible := max prior due
  [eligible - due, sent - eligible, verified - sent, verified - due]

theorem account (prior due sent verified : Nat)
    (eligible : max prior due ≤ sent) (ordered : sent ≤ verified) :
    (max prior due - due) + (sent - max prior due) + (verified - sent)
      = verified - due := by omega

structure Job where
  due : Nat
  cost : Nat  -- eligible to verified, including client dispatch

-- Newest job first. Earlier requests can delay the newest request.
def finish : List Job → Nat
  | [] => 0
  | j :: older => max j.due (finish older) + j.cost

-- Check every possible starting point for a contiguous suffix ending
-- here. Each step charges the job's cost against the remaining budget.
def fits : List Job → Nat → Bool
  | [], _ => true
  | j :: older, budget =>
      decide (j.due + j.cost ≤ budget) && fits older (budget - j.cost)

theorem deadline (jobs : List Job) (budget : Nat) :
    fits jobs budget = true ↔ finish jobs ≤ budget := by
  induction jobs generalizing budget with
  | nil => simp [finish, fits]
  | cons j older ih =>
    simp only [finish, fits, Bool.and_eq_true, decide_eq_true_eq, ih]
    omega

-- Both requests fit alone. Only the combined suffix catches the miss.
example : fits [⟨4, 4⟩, ⟨0, 7⟩] 10 = false := by decide

-- Replay one batch in schedule order. Recover the predecessor from the
-- lane, never from the preceding row (which belongs to another socket).
def replay (window : Nat) (values : Array Nat) : Bool := Id.run do
  if values.size != 256 * 6 + 4 then return false
  let mut counts := #[0, 0, 0, 0]
  let mut lanes : Array (List Job) := Array.replicate 16 []
  for i in [:256] do
    let older := lanes[i % 16]!
    let prior := finish older
    let due := (i * window) / 256
    let sent := values[i * 6]!
    let verified := values[i * 6 + 1]!
    if sent < max prior due || verified ≤ sent then return false
    let reported := (values.extract (i * 6 + 2) (i * 6 + 6)).toList
    if parts prior due sent verified != reported then return false
    let jobs := Job.mk due (verified - max prior due) :: older
    if finish jobs != verified || fits jobs window != decide (verified ≤ window) then
      return false
    -- Classify directly from timestamps, independently of Python's
    -- aggregate differences. Only one of the four categories applies.
    let bucket := if prior > window then 1 else if sent > window then 2
                  else if verified > window then 3 else 0
    counts := counts.set! bucket (counts[bucket]! + 1)
    lanes := lanes.set! (i % 16) jobs
  return counts == values.extract (256 * 6) values.size

-- Batch count and repeating windows in milliseconds. The schedule is
-- fixed independently of the durations in the submitted trace.
def schedule : List String → IO (Nat × Array Nat)
  | [] | ["mixed"] => pure (80, #[500, 500, 500, 500, 2000])
  | ["standby"] => pure (80, #[2000, 500, 500, 500, 6000])
  | ["saturation"] => pure (256, #[500])
  | _ => throw (IO.userError "expected mixed, standby or saturation")

end Mixed

def main (args : List String) : IO Unit := do
  let (batches, windows) ← Mixed.schedule args
  let input ← IO.getStdin
  for i in [:batches] do
    let line ← input.getLine
    let some (window :: values) := (line.trim.splitOn " ").mapM String.toNat?
      | throw (IO.userError "bad trace")
    let expected := windows[i % windows.size]! * 1000000
    unless window == expected && Mixed.replay window values.toArray do
      throw (IO.userError s!"invalid batch {i + 1}")
  unless (← input.getLine).isEmpty do throw (IO.userError "trailing data")
  IO.println s!"Checked {batches} batches and {batches * 256} scheduled replies."
