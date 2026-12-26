import Window

namespace Decision
open Window

-- Compare eligibility on a fixed clock sample. Different thresholds can
-- still give the same answer, for example after 700 ms without a new move.
def differs (mine now moved : Nat) : Bool :=
  decide (baseline now moved ≤ now - mine) != decide (threshold mine now moved ≤ now - mine)

theorem exact (mine now moved : Nat) (active : 0 < mine) :
    differs mine now moved = true ↔
    mine ≤ moved ∧ moved + crowd ≤ now ∧ now < mine + window := by
  simp only [differs, bne_iff_ne, ne_eq, decide_eq_decide]
  unfold threshold baseline crowd quiet window
  repeat' split
  all_goals omega

-- idle_wait needs both notice and selection on the same idle interval.
-- Either disagreement blocks that pair. A fresh poll can change the move,
-- queue, rank or clock, so this does not predict a later pair or CPU use.
theorem blocksPair (mine a b ma mb : Nat) (active : 0 < mine)
    (changed : differs mine a ma = true ∨ differs mine b mb = true) :
    ¬ (threshold mine a ma ≤ a - mine ∧ threshold mine b mb ≤ b - mine) := by
  have first := (bracket mine a ma active).1
  have second := (bracket mine b mb active).1
  simp only [differs, bne_iff_ne, ne_eq, decide_eq_decide] at changed
  omega

def check : List Nat → IO Unit
  | [] => pure ()
  | mine :: now :: moved :: rest => do
    unless 0 < mine ∧ mine < 2^64 - 1 ∧ mine ≤ now ∧ now < 2^64 ∧ moved + crowd < 2^64 do
      throw (IO.userError s!"invalid timestamps {mine} {now} {moved}")
    IO.println s!"{baseline now moved} {threshold mine now moved} {(differs mine now moved).toNat}"
    check rest
  | _ => throw (IO.userError "expected mine now moved")

end Decision

-- Import Window's declarations up to its standalone main. Each input
-- triple prints both thresholds in ns, then 1 for different eligibility.
def main (args : List String) : IO Unit := do
  let some stamps := args.mapM String.toNat? | throw (IO.userError "expected nanoseconds")
  if stamps.isEmpty then throw (IO.userError "expected mine now moved")
  Decision.check stamps
