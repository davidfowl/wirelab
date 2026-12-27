import Std

namespace Reuse

/- Each completed exchange may leave one allocation with the visitor.
   On leaving, only worker mode retains that allocation. We assume an
   exclusive move, empty logical contents after clear, and that the
   observed capacity does not change during that move. -/
inductive Mode where
  | fresh | visit | worker
  deriving DecidableEq

def keep (mode : Mode) (capacity : Nat) (leaving : Bool) : Nat :=
  if mode = .fresh ∨ capacity > 65536 ∨ (leaving ∧ mode = .visit) then 0
  else capacity

theorem bounded (mode : Mode) (capacity : Nat) (leaving : Bool) :
    keep mode capacity leaving ≤ 65536 := by
  unfold keep
  split <;> omega

theorem sleeping (mode : Mode) (capacity : Nat) (nonworker : mode ≠ .worker) :
    keep mode capacity true = 0 := by
  cases mode <;> simp_all [keep]

theorem total (capacities : List Nat) :
    (capacities.map (fun c => keep .worker c true)).sum ≤ capacities.length * 65536 := by
  induction capacities with
  | nil => simp
  | cons c rest ih =>
    simp only [List.map_cons, List.sum_cons, List.length_cons, Nat.add_mul, Nat.one_mul]
    have := bounded .worker c true
    omega

theorem eight (capacities : List Nat) (count : capacities.length = 8) :
    (capacities.map (fun c => keep .worker c true)).sum ≤ 524288 := by
  have bound := total capacities
  rw [count] at bound
  exact bound

-- The native check reads capacity before appending to the next response.
def probes (mode : Mode) : List Nat :=
  [keep mode 65536 false, keep mode 65536 true, keep mode 65537 false]

example : probes .fresh = [0, 0, 0] := by decide
example : probes .visit = [65536, 0, 0] := by decide
example : probes .worker = [65536, 65536, 0] := by decide

end Reuse

-- Emit the predictions using the same units and row order as check.py.
def main : IO Unit := do
  for (name, mode) in [("fresh", Reuse.Mode.fresh), ("visit", .visit), ("worker", .worker)] do
    IO.println (name ++ " (" ++ String.intercalate ", " ((Reuse.probes mode).map toString) ++ ")")
