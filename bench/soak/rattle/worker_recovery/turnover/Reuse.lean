import Std

namespace Reuse

-- #257. One pool, no competing traffic. Each admitted full-size request
-- checks out once and returns a vector of exactly the required length and
-- capacity once. Assume successful allocations, atomic take/give operations
-- and a hit counter that never saturates. IDs do not affect these counts.
structure Counts where
  idle : Nat
  hits : Nat
  deriving DecidableEq

def take (s : Counts) : Counts :=
  if s.idle = 0 then s else ⟨s.idle - 1, s.hits + 1⟩

def give (cap : Nat) (s : Counts) : Counts :=
  if s.idle < cap then ⟨s.idle + 1, s.hits⟩ else s

def repeatOp (op : Counts → Counts) (s : Counts) : Nat → Counts
  | 0 => s
  | n + 1 => op (repeatOp op s n)

theorem checkouts (s : Counts) (n : Nat) :
    repeatOp take s n = ⟨s.idle - n, s.hits + min s.idle n⟩ := by
  induction n with
  | zero => simp [repeatOp]
  | succ n ih =>
    rw [repeatOp, ih]
    simp only [take]
    split <;> simp only [Counts.mk.injEq] <;> constructor <;> omega

theorem returns (cap : Nat) (s : Counts) (n : Nat) (fits : s.idle ≤ cap) :
    repeatOp (give cap) s n = ⟨min cap (s.idle + n), s.hits⟩ := by
  induction n with
  | zero => simp [repeatOp, Nat.min_eq_right fits]
  | succ n ih =>
    rw [repeatOp, ih]
    simp only [give]
    split <;> simp only [Counts.mk.injEq, and_true] <;> omega

-- All n checkouts must precede the first return. Each phase may run in
-- any worker order. Admission alone does not establish this ordering.
def wave (cap n : Nat) (s : Counts) : Counts :=
  repeatOp (give cap) (repeatOp take s n) n

theorem overlap (cap n : Nat) (s : Counts) (fits : s.idle ≤ cap) :
    wave cap n s = ⟨min cap (max s.idle n), s.hits + min s.idle n⟩ := by
  rw [wave, checkouts, returns]
  · simp only [Counts.mk.injEq, and_true]
    omega
  · simp only
    omega

-- A and B check out before either returns. Return A before C checks
-- out and C reuses A's vector. Both runs end with the same idle count.
theorem earlyReturn :
    let empty : Counts := ⟨0, 0⟩
    let afterAB := take (take empty)
    let afterC := take (give 2 afterAB)
    wave 2 3 empty = ⟨2, 0⟩ ∧
    give 2 (give 2 afterC) = ⟨2, 1⟩ := by decide

#print axioms overlap
#print axioms earlyReturn
end Reuse
