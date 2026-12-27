import Std

-- One cumulative counter. Endpoints follow first, go, done and last.
-- The process may be descheduled arbitrarily between snapshots.
theorem partition (a b c d : Nat) (ab : a ≤ b) (bc : b ≤ c) (cd : c ≤ d) :
    d - a = (b - a) + (c - b) + (d - c) ∧
    (d - a = c - b ↔ a = b ∧ c = d) := by
  omega

-- The two read points x,y fall somewhere in the go and done samples.
-- The client wall duration w is contained between the two samples.
theorem excess (a b c d x y w : Nat) (hx : a ≤ x ∧ x ≤ b)
    (hy : c ≤ y ∧ y ≤ d) (inside : b + w ≤ c) :
    c - b - w ≤ y - x - w ∧ y - x - w ≤ d - a - w := by
  omega

-- The per-thread scans enclose the process CPU clock. Assume covered
-- non-JIT CPU in that clock is bounded by its wider matched readings.
-- Include unobserved tasks and any accounting shortfall in unassigned.
theorem minimum (cpu matched jit actual unassigned : Nat)
    (subset : jit ≤ matched)
    (accounted : cpu ≤ (matched - jit) + actual + unassigned) :
    cpu + jit - matched ≤ actual + unassigned := by
  omega

-- With no bound on unassigned, the JIT-only lower bound can be zero.
example : (100 : Nat) ≤ (110 - 60) + 0 + 50 := by decide

-- Even an inner increase can precede the first request. Assume m and n
-- bracket the actual measured requests inside the interval [b,c].
example : ∃ b m n c : Nat, b ≤ m ∧ m ≤ n ∧ n ≤ c ∧ c - b > 0 ∧ n - m = 0 :=
  ⟨1, 2, 2, 2, by decide⟩

def main (args : List String) : IO Unit := do
  for arg in args do
    match (arg.splitOn ",").mapM String.toNat? with
    | some [cpu,matched,jit] =>
      unless jit ≤ matched do throw (IO.userError "invalid subset")
      IO.println (cpu + jit - matched)
    | some [a,b,c,d] =>
      unless a ≤ b && b ≤ c && c ≤ d do
        throw (IO.userError "counter moved backwards")
      IO.println s!"{b-a} {c-b} {d-c}"
    | some [a,b,c,d,w] =>
      unless a ≤ b && b+w ≤ c && c ≤ d do
        throw (IO.userError "timestamps do not enclose the client clock")
      IO.println s!"{c-b-w} {d-a-w}"
    | _ => throw (IO.userError "expected a CPU triple, four counters or four timestamps and elapsed ns")
