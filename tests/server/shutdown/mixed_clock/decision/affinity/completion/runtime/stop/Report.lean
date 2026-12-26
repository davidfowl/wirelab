import Std

namespace Report

-- Monotonic nanoseconds on a common clock. Assume the stop line's LF
-- becomes available in the pipe during ShutdownProbe's Console.WriteLine.
-- The reader may receive it before the host records the printed marker.
def bounds (writing printed received returned : Nat) : Nat × Nat :=
  (returned - min printed received, returned - writing)

theorem elapsed (writing printed received returned delivered : Nat)
    (started : writing ≤ delivered) (available : delivered ≤ min printed received)
    (observed : received ≤ returned) :
    delivered + (returned - delivered) = returned ∧
    (bounds writing printed received returned).1 ≤ returned - delivered ∧
    returned - delivered ≤ (bounds writing printed received returned).2 := by
  unfold bounds
  omega

-- No tighter interval follows from these markers alone. The CLI checks
-- exactly the order needed to keep both endpoints free of truncation.
theorem attainable (writing printed received returned delay : Nat)
    (valid : writing ≤ min printed received) (observed : received ≤ returned)
    (lo : (bounds writing printed received returned).1 ≤ delay)
    (hi : delay ≤ (bounds writing printed received returned).2) :
    ∃ delivered, writing ≤ delivered ∧ delivered ≤ min printed received ∧
      delivered + delay = returned := by
  refine ⟨returned - delay, ?_⟩
  unfold bounds at lo hi
  omega

-- The same late receipt permits delivery on either side of the deadline.
example :
    let writing := 90
    let deadline := 100
    let received := 110
    let returned := 115
    let printed := 120
    deadline < received ∧ received ≤ returned ∧
    writing ≤ 95 ∧ 95 < deadline ∧ deadline < 105 ∧ 105 ≤ min printed received ∧
    bounds writing printed received returned = (5, 25) := by decide

end Report

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [writing, printed, received, returned] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected writing,printed,received,returned")
    if writing > min printed received || received > returned then
      throw (IO.userError "unordered stop report markers")
    let (lo, hi) := Report.bounds writing printed received returned
    IO.println s!"{lo} {hi}"
