-- Measure the 10% gate in integer KiB. Keep the actual baseline fixed.
def needed (first later : Nat) := later - (11 * first / 10)

theorem enough (first later saved : Nat) :
    10 * (later - saved) ≤ 11 * first ↔ needed first later ≤ saved := by
  unfold needed
  omega

-- If the intervention lowers both readings, the requirement can
-- become stricter. At a lower baseline, the same saving need not work.
theorem lowerFirst (first later removed : Nat) :
    needed first later ≤ needed (first - removed) later := by
  unfold needed
  omega

example : needed 100 110 = 0 ∧ needed 50 60 = 5 := by decide

-- Ask how much would still be needed even with all incremental
-- huge pages gone at the later sample. This says nothing about
-- whether a real policy could achieve that change.
def remaining (first later oldHuge newHuge : Nat) :=
  needed first later - (newHuge - oldHuge)

theorem shortfall (first later oldHuge newHuge saved : Nat)
    (bounded : saved ≤ newHuge - oldHuge)
    (gap : remaining first later oldHuge newHuge > 0) :
    10 * (later - saved) > 11 * first := by
  unfold remaining at gap
  have relation := enough first later saved
  omega

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [a, b, c, d] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected first,later,oldHuge,newHuge")
    IO.println s!"{needed a b} {remaining a b c d}"
