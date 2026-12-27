import Std

-- One cumulative counter, sampled outside the client call. Its actual read
-- point need not coincide with the read points for the other two counters.
-- Assume monotone, up-to-date observations with no reset or wrap.
theorem enclosed (a b c d : Nat) (ab : a ≤ b) (bc : b ≤ c) (cd : c ≤ d) :
    c - b ≤ d - a ∧ (a = d → b = c) := by
  omega

def quiet (m i t n j u : Nat) : Bool := decide (m = n ∧ i = j ∧ t = u)

-- Apply enclosed separately for method count, IL bytes and compilation ticks.
theorem noReportedChange (m i t n j u : Nat)
    (mb ib tb me ie te : Nat)
    (methods : m ≤ mb ∧ mb ≤ me ∧ me ≤ n)
    (bytes : i ≤ ib ∧ ib ≤ ie ∧ ie ≤ j)
    (ticks : t ≤ tb ∧ tb ≤ te ∧ te ≤ u)
    (ok : quiet m i t n j u = true) : quiet mb ib tb me ie te = true := by
  simp only [quiet, decide_eq_true_eq] at *
  exact ⟨(enclosed m mb me n methods.1 methods.2.1 methods.2.2).2 ok.1,
         (enclosed i ib ie j bytes.1 bytes.2.1 bytes.2.2).2 ok.2.1,
         (enclosed t tb te u ticks.1 ticks.2.1 ticks.2.2).2 ok.2.2⟩

-- A single reported completion before the timed GETs defeats the converse.
example : quiet 1 10 1 2 20 2 = false ∧ quiet 2 20 2 2 20 2 = true := by decide

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [m, i, t, n, j, u] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected two triples of cumulative JIT counters")
    IO.println (quiet m i t n j u)
