import Std

namespace Publication

-- The public task is monotone. A read of its state occurs at an unknown
-- instant inside each bracket. Equal ticks permit either event order.
structure Sample where
  start : Nat
  stop : Nat
  pending : Bool

def possible (s : Sample) (published : Nat) : Prop :=
  ∃ t, s.start ≤ t ∧ t ≤ s.stop ∧
    (if s.pending then t ≤ published else published ≤ t)

def lower (s : Sample) := if s.pending then s.start else 0
def upper (s : Sample) (limit : Nat) := if s.pending then limit else s.stop

theorem one (s : Sample) (p limit : Nat) (valid : s.start ≤ s.stop) (bound : p ≤ limit) :
    possible s p ↔ lower s ≤ p ∧ p ≤ upper s limit := by
  unfold possible lower upper
  cases s.pending
  · simp only [Bool.false_eq_true, ↓reduceIte]
    constructor
    · rintro ⟨_, _, _, _⟩; omega
    · intro h; exact ⟨s.stop, valid, Nat.le_refl _, h.2⟩
  · simp only [↓reduceIte]
    constructor
    · rintro ⟨_, _, _, _⟩; omega
    · intro h; exact ⟨s.start, Nat.le_refl _, valid, h.1⟩

-- The write cannot complete inside its own finally. The adapter's
-- observation follows completion. Add callback and cleanup samples.
theorem window (exit seen p : Nat) (a b : Sample)
    (ha : a.start ≤ a.stop) (hb : b.start ≤ b.stop) :
    (exit ≤ p ∧ p ≤ seen ∧ possible a p ∧ possible b p) ↔
      (max exit (max (lower a) (lower b)) ≤ p ∧
       p ≤ min seen (min (upper a seen) (upper b seen))) := by
  constructor
  · rintro ⟨h, k, x, y⟩
    rw [one a p seen ha k] at x
    rw [one b p seen hb k] at y
    omega
  · intro h
    have k : p ≤ seen := by omega
    rw [one a p seen ha k, one b p seen hb k]
    omega

end Publication

-- Recompute the same endpoints for each retained pair of status samples.
open Publication in
def main (args : List String) : IO Unit := do
  for line in args do
    let [exit, seen, a1, a2, a3, b1, b2, b3] := (line.splitOn ",").map String.toNat!
      | throw (IO.userError "expected two status samples")
    let a : Sample := ⟨a1, a2, a3 == 1⟩
    let b : Sample := ⟨b1, b2, b3 == 1⟩
    IO.println s!"{max exit (max (lower a) (lower b))} {min seen (min (upper a seen) (upper b seen))}"
