import Std

namespace Pool

-- Cumulative byte volumes in one event stream. Assume every fresh array
-- counts once as both allocated and rented, using the same capacity.
-- A repeated rental contributes again. No object identity or residency
-- follows from the totals, even when all bytes have been returned.
structure Sample where
  rented : Nat
  allocated : Nat
  returned : Nat

def valid (a b : Sample) : Bool :=
  a.rented == a.returned && b.rented == b.returned &&
  a.allocated ≤ a.rented && a.rented ≤ b.rented && a.allocated ≤ b.allocated &&
  b.allocated + a.rented ≤ b.rented + a.allocated

def rentals (a b : Sample) := b.rented - a.rented
def fresh (a b : Sample) := b.allocated - a.allocated
def reused (a b : Sample) := rentals a b - fresh a b

-- The cross-sum check prevents saturating subtraction from hiding a
-- negative reuse volume, even if both cumulative snapshots look valid.
theorem partition (a b : Sample) (ok : valid a b) :
    a.returned ≤ b.returned ∧ b.allocated ≤ b.rented ∧
    rentals a b = b.returned - a.returned ∧
    fresh a b + reused a b = rentals a b := by
  simp [valid] at ok
  unfold reused fresh rentals
  omega

end Pool

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some [r, f, t, r', f', t'] := words.mapM String.toNat?
      | throw (IO.userError "expected two rental, allocation and return triples")
    let a : Pool.Sample := ⟨r, f, t⟩
    let b : Pool.Sample := ⟨r', f', t'⟩
    unless Pool.valid a b do throw (IO.userError "invalid pool counters")
    IO.println s!"{Pool.rentals a b} {Pool.fresh a b} {Pool.reused a b}"
