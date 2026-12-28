import Std

-- pending covers an upload or an unsent reply. free is the Boolean
-- sample after publication. "send" means attempt, not successful receive.
def decideLook (reports remaining used bytes large closing pending estimate free : Nat) : String :=
  if estimate ≤ 50000 ∨ free = 0 then "none"
  else if reports = 1 ∧ remaining = 0 ∧ used > 0 ∧ bytes > 0 ∧
          large = 0 ∧ closing = 0 ∧ pending = 0 then "skip"
  else "send"

theorem skipOnly (r n u b l c p t f : Nat) :
    decideLook r n u b l c p t f = "skip" ↔
      50000 < t ∧ 0 < f ∧ r = 1 ∧ n = 0 ∧ u ≠ 0 ∧ b ≠ 0 ∧ l = 0 ∧ c = 0 ∧ p = 0 := by
  unfold decideLook
  split
  · simp <;> omega
  · split <;> simp <;> omega

theorem untouched (r n u b l c p t f : Nat) :
    decideLook r n u b l c p t f = "none" ↔ t ≤ 50000 ∨ f = 0 := by
  unfold decideLook
  split
  · simp_all
  · split <;> simp_all

def grade (arg : String) : IO String := do
  let some [r,n,u,b,l,c,p,t,f] := (arg.splitOn ",").mapM String.toNat?
    | throw (IO.userError "expected nine natural values")
  unless l ≤ 1 ∧ c ≤ 1 ∧ p ≤ 1 ∧ f ≤ 1 do
    throw (IO.userError "expected Boolean flags")
  return decideLook r n u b l c p t f

def main (args : List String) : IO Unit := do
  if args.isEmpty then throw (IO.userError "missing look decisions")
  let rows ← args.mapM grade
  for row in rows do IO.println row
