import Std

/- RSS in KiB, fresh is the number of newly present 4 KiB pages.
   Keep period zero fixed. This is a sensitivity bound, not a model of
   Linux accounting or a prediction of what an unmap will reclaim. -/
def survives (base later fresh : Nat) : Bool :=
  decide (later > 11 * base / 10 + 4 * fresh)

theorem survives_iff (base later fresh : Nat) :
    survives base later fresh = true ↔
      ∀ removed : Nat, removed ≤ 4 * fresh → 10 * (later - removed) > 11 * base := by
  simp only [survives, decide_eq_true_eq]
  constructor
  · intro h removed bound
    omega
  · intro h
    specialize h (4 * fresh) (by omega)
    omega

example : !survives 1000 1104 1 && survives 1000 1105 1 := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [base, later, fresh] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected base,later,fresh")
    IO.println (survives base later fresh)
