import Std

def hole (stamp : Nat) : Nat := if stamp = 0 then 1 else 0

def update (n old next : Nat) : Nat :=
  if old = 0 ∧ next ≠ 0 then n - 1
  else if old ≠ 0 ∧ next = 0 then n + 1
  else n

-- All other slots in this room contribute rest vacancies.
theorem exactCount (rest old next : Nat) :
    update (rest + hole old) old next = rest + hole next := by
  by_cases a : old = 0 <;> by_cases b : next = 0 <;> simp [update, hole, a, b]

theorem packed (a b c d : Nat) :
    a + b + c + d = 0 ↔ a = 0 ∧ b = 0 ∧ c = 0 ∧ d = 0 := by omega

def main : IO Unit := do
  for rest in [0, 1, 255, 1023] do
    for old in [0, 12, 18446744073709551615] do
      for next in [0, 13, 18446744073709551615] do
        IO.println s!"{rest} {old} {next} {update (rest + hole old) old next}"
