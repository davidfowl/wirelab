-- Structural recursion keeps small samples reducible by the kernel.
def place (x : Nat) : List Nat → List Nat
  | [] => [x]
  | y :: ys => if x ≤ y then x :: y :: ys else y :: place x ys

-- Compare twice the median, so even samples need no rounding.
-- The caller checks nonempty matched batches and equal units.
def middle (xs : List Nat) : Nat :=
  let sorted := xs.foldr place []
  sorted[(xs.length - 1) / 2]?.getD 0 + sorted[xs.length / 2]?.getD 0

-- Can one nondecreasing score of median syscall count reproduce
-- the strict order of the two historical CPU medians?
def fits (a b u v : List Nat) : Prop :=
  ∃ score : Nat → Nat,
    (∀ x y, x ≤ y → score x ≤ score y) ∧
    (middle u > middle v ↔ score (middle a) > score (middle b))

theorem reversal (a b u v : List Nat)
    (calls : middle a ≤ middle b) (cpu : middle u > middle v) :
    ¬fits a b u v := by
  rintro ⟨_, ordered, agrees⟩
  exact Nat.not_lt_of_ge (ordered _ _ calls) (agrees.mp cpu)

#print axioms reversal
