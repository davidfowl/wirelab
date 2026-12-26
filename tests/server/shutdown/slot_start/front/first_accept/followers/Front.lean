import Std

namespace Front

-- Worker zero serves the front GET on its first successful accept.
-- No other handler can enter before the follower broadcast starts.
def consistent (first front broadcast : Nat) : Bool :=
  decide (min front broadcast ≤ first ∧ first ≤ front)

theorem earliest (first front broadcast : Nat) :
    consistent first front broadcast = true ↔
      ∃ other, broadcast ≤ other ∧ first = min front other := by
  simp only [consistent, decide_eq_true_eq]
  constructor
  · intro h
    exact ⟨max first broadcast, by omega, by omega⟩
  · rintro ⟨_, _, _⟩
    omega

theorem before (first front broadcast : Nat)
    (h : consistent first front broadcast = true) (early : first < broadcast) :
    first = front := by
  rw [earliest] at h
  obtain ⟨_, _, _⟩ := h
  omega

#print axioms earliest
#print axioms before

end Front

def main (args : List String) : IO Unit := do
  for line in args do
    let some [first, front, broadcast] := (line.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected first handler, front handler and broadcast start")
    IO.println (if Front.consistent first front broadcast then "possible" else "impossible")
