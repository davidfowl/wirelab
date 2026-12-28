import Std

namespace Chunk

def reserve (chunked : Bool) (limit decoded : Nat) : Nat :=
  if chunked && limit == 4194304 && decoded ≥ 24576 then
    if decoded ≥ 327680 then 4194304 else 393216
  else 0

theorem grant (kind : Bool) (limit n : Nat) (admitted : n ≤ limit) :
    let t := reserve kind limit n
    t = 0 ∨ (n ≤ t ∧ t ≤ limit ∧ t ≤ 16 * n) := by
  dsimp only [reserve]
  simp only [Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq, and_true, true_and]
  split
  · rename_i h
    split <;> omega
  · simp

theorem window (n offer : Nat) (small : n < 327680) (cap : offer ≤ 65536) :
    n + offer ≤ 393216 := by omega

-- Exact intervals where the explicit request alone breaks the previous
-- capacity ceiling, even without allocator rounding or speculative resize.
theorem excessive (n : Nat) :
    reserve true 4194304 n > max 8 (2 * n - 1) ↔
    (24576 ≤ n ∧ n ≤ 196608) ∨ (327680 ≤ n ∧ n ≤ 2097152) := by
  dsimp only [reserve]
  simp only [Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq, and_true, true_and]
  split <;> first | omega | (split <;> omega)

end Chunk

def main (args : List String) : IO Unit := do
  for arg in args do
    let some [k,n,cap] := (arg.splitOn ",").mapM String.toNat?
      | throw (IO.userError "expected chunked,length,capacity")
    let t := Chunk.reserve (k == 1) 4194304 n
    unless k ≤ 1 && n ≤ 4194304 && cap ≥ n && (t == 0 || cap == t) do
      throw (IO.userError "native vector differs from decoded target")
    let ceiling := if n == 0 then 0 else max 8 (2*n-1)
    IO.println s!"{decide (cap > ceiling)}"
