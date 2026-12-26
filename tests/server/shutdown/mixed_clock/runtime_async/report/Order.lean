import Std

namespace ReportOrder

-- Clock.cs Report emits one ASCII line on Linux, including LF. The
-- successful outcome comes from the task, not the socket byte count.
def line (written : Bool) : String :=
  if written then "written 2\n" else "interrupted 2\n"

def size (written : Bool) : Nat := (line written).utf8ByteSize

example : size true = 10 ∧ size false = 14 := by decide

structure Report where
  written : Bool
  printing : Nat
  visible : Nat  -- final byte enters the pipe
  printed : Nat

structure Sample where
  before : Nat
  point : Nat    -- FIONREAD linearization point
  checked : Nat
  pending : Nat

-- decision/affinity/capture.py snapshot before the first control_line
-- after draining. Assume comparable monotonic clocks, intact publication
-- before WriteLine returns, no read-ahead or competing consumer and an
-- exact byte count. Other reports may be present too. The pipe can expose
-- a partial line before the newline. Tied timestamps do not order events.
def agrees (r : Report) (s : Sample) : Prop :=
  r.printing ≤ r.visible ∧ r.visible ≤ r.printed ∧
  s.before ≤ s.point ∧ s.point ≤ s.checked ∧
  ∃ own other : Nat, s.pending = own + other ∧
    own ≤ size r.written ∧ (s.point < r.printing → own = 0) ∧
    (r.visible < s.point → own = size r.written)

theorem intact {r : Report} {s : Sample} (valid : agrees r s)
    (earlier : r.printed < s.before) : size r.written ≤ s.pending := by
  obtain ⟨_, _, _, _, own, other, _, _, _, _⟩ := valid
  omega

theorem empty {r : Report} {s : Sample} (valid : agrees r s)
    (zero : s.pending = 0) : ¬ r.printed < s.before := by
  intro earlier
  have h := intact valid earlier
  rw [zero] at h
  revert h; cases r.written <;> decide

-- Same reader projection as mixed_clock/replay.py's report and check
-- controls. All 16 MiB arrived, and the first line is interrupted 3.
-- Writer 2 can still report either outcome later. These witnesses project
-- only pipe order, not a proof of runtime scheduling or task semantics.
def mismatch (body : Nat) (first : String) (r : Report) (s : Sample) : Prop :=
  body = 16 * 1024 * 1024 ∧ first = "interrupted 3\n" ∧ agrees r s ∧
    s.pending = first.utf8ByteSize ∧ s.point < r.printing

example (written : Bool) :
    mismatch 16777216 "interrupted 3\n" ⟨written, 7, 8, 9⟩ ⟨4, 5, 6, 14⟩ := by
  refine ⟨rfl, rfl, ⟨by simp, by simp, by decide, by decide,
    0, 14, rfl, Nat.zero_le _, fun _ => rfl, ?_⟩, rfl, by simp⟩
  simp

-- An empty sample need not stay empty through checked. Writer 2 may have
-- finished during the bracket, before snapshot returns to its caller.
example : agrees ⟨true, 5, 6, 7⟩ ⟨3, 4, 8, 0⟩ := by
  refine ⟨by decide, by decide, by decide, by decide, 0, 0,
    rfl, Nat.zero_le _, fun _ => rfl, by decide⟩

end ReportOrder

open ReportOrder

-- Necessary condition on the four observed fields. The two invisible
-- instants in agrees are deliberately absent from the executable test.
def lowerBound (written : Bool) (printed before pending : Nat) : Bool :=
  decide (printed < before → size written ≤ pending)

theorem required {r : Report} {s : Sample} (valid : agrees r s) :
    lowerBound r.written r.printed s.before s.pending = true := by
  exact decide_eq_true (intact valid)

def main (args : List String) : IO Unit := do
  for arg in args do
    let [w, printed, before, pending] := (arg.splitOn ",").map String.toNat!
      | throw (IO.userError "invalid sample")
    if w > 1 || !lowerBound (w == 1) printed before pending then
      throw (IO.userError "missing writer 2 bytes")
    IO.println (size (w == 1))
