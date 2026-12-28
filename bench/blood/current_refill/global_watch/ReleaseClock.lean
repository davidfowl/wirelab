import Std

-- kind is an observed branch: 1 for a zero read, 2 for expiry at
-- look_at_clock's sampled now. The deadline alone cannot choose one.
def classify (kind start deadline decision freed : Nat) : Option String :=
  if 0 < start ∧ deadline = start + 100000000 ∧ start ≤ decision ∧ decision ≤ freed then
    if kind = 1 then some "eof"
    else if kind = 2 ∧ deadline ≤ decision then some "timer"
    else none
  else none

theorem unmarked (s d t f : Nat) : classify 0 s d t f = none := by
  simp [classify]

theorem expiry (k s d t f : Nat) :
    classify k s d t f = some "timer" ↔
      k = 2 ∧ 0 < s ∧ d = s + 100000000 ∧ d ≤ t ∧ t ≤ f := by
  by_cases h1 : k = 1 <;> by_cases h2 : k = 2 ∧ d ≤ t <;>
    simp [classify, h1, h2] <;> omega

-- Even identical clock values can accompany either branch.
theorem ambiguous (s t f : Nat) (hs : 0 < s) (ht : s + 100000000 ≤ t) (hf : t ≤ f) :
    classify 1 s (s + 100000000) t f = some "eof" ∧
    classify 2 s (s + 100000000) t f = some "timer" := by
  have h : s ≤ t := by omega
  simp [classify, hs, ht, hf, h]

-- With eight protected slots, the controlled 925 ms last suffix
-- cannot yield a timely response if reuse requires timer expiry.
theorem heldMinimum (wait suffix s d t f reply : Nat)
    (held : wait + 925000000 ≤ suffix) (issued : suffix ≤ s)
    (observed : classify 2 s d t f = some "timer") (order : f ≤ reply) :
    wait + 1025000000 ≤ reply := by
  rw [expiry] at observed
  omega

def grade (arg : String) : IO String := do
  let some [kind, s, d, t, f] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected five release marks")
  let some result := classify kind s d t f
    | throw (IO.userError "missing or invalid release evidence")
  return result

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing release marks")
  let rows ← args.mapM grade
  for result in rows do IO.println result
