import Std

namespace Replacement

-- Before and after are sums of requests already served on currently
-- open sockets. Each quota-driven redial removes exactly one quota.
def possible (quota gets dials : Nat) : Bool :=
  let margin := 4 * (quota - 1)
  decide (gets ≤ quota * dials + margin ∧ quota * dials ≤ gets + margin)

theorem bounds {q n d first last : Nat}
    (balance : first + n = q * d + last)
    (before : first ≤ 4 * (q - 1)) (after : last ≤ 4 * (q - 1)) :
    possible q n d = true := by
  unfold possible
  simp only [decide_eq_true_eq]
  omega

example (d : Nat) : possible 100 20000 d = true ↔ 197 ≤ d ∧ d ≤ 203 := by
  unfold possible
  simp only [decide_eq_true_eq]
  omega

example (d : Nat) : possible 1000 20000 d = true ↔ 17 ≤ d ∧ d ≤ 23 := by
  unfold possible
  simp only [decide_eq_true_eq]
  omega

end Replacement

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [q, n, d] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected quota,requests,dials")
    IO.println (Replacement.possible q n d)
