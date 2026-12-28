import Std

namespace Ledger

-- Flatten the process tree once, including the master. Each phase is
-- charged on its own process clock. The input must supply disjoint windows.
-- Totals can detect overcharging but cannot prove disjointness or membership.
structure Process where
  whole : Nat
  setup : Nat
  first : Nat
  timed : Nat
  reuse : Nat
  close : Nat

def used (p : Process) := p.setup + p.first + p.timed + p.reuse + p.close
def remainder (p : Process) := p.whole - used p

def total (f : Process → Nat) : List Process → Nat
  | [] => 0
  | p :: ps => f p + total f ps

open Process

theorem balance (ps : List Process) (valid : ∀ p ∈ ps, used p ≤ p.whole) :
    total whole ps = total setup ps + total first ps + total timed ps +
      total reuse ps + total close ps + total remainder ps := by
  induction ps with
  | nil => rfl
  | cons p ps ih =>
    obtain ⟨within, rest⟩ := List.forall_mem_cons.mp valid
    specialize ih rest
    have localSum : p.whole = used p + remainder p := by unfold remainder; omega
    unfold used at localSum
    simp only [total]
    omega

def parse : List Nat → Option (List Process)
  | [] => some []
  | w :: s :: f :: t :: r :: c :: more => do
    let p : Process := ⟨w, s, f, t, r, c⟩
    guard (used p ≤ w)
    return p :: (← parse more)
  | _ => none

def report (ps : List Process) :=
  String.intercalate " " ([whole, setup, first, timed, reuse, close, remainder].map
    (fun f => toString (total f ps)))

end Ledger

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some ps := (words.mapM String.toNat?).bind Ledger.parse
      | throw (IO.userError "expected complete non-overcharged process rows")
    if ps.isEmpty then throw (IO.userError "expected at least one process")
    IO.println (Ledger.report ps)
