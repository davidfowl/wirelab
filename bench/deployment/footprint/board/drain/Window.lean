import Std

namespace Drain

-- Assume a finite, ordered stream. A positive-capacity read consumes the
-- indicated prefix, returning zero exactly at EOF. Model successful drains
-- only. No assertion about deadlines, cancellation or actual pool buckets.
def valid (cap remaining : Nat) : List Nat → Bool
  | [] => false
  | n :: ns =>
    if n = 0 then remaining == 0 && ns.isEmpty
    else n ≤ cap && n ≤ remaining && valid 8192 (remaining - n) ns

-- The 8192 lease spans the whole loop. The optional 256 lease is returned
-- before acquiring it. Charge requested capacity once per return.
def clearBytes (cap : Nat) (reads : List Nat) : Nat :=
  if cap = 256 then 256 + (if reads.head? == some 0 then 0 else 8192)
  else 8192

theorem consumed (cap len : Nat) (xs : List Nat) (ok : valid cap len xs) :
    xs.sum = len := by
  induction xs generalizing cap len with
  | nil => simp [valid] at ok
  | cons n ns ih =>
    by_cases eof : n = 0
    · simp [valid, eof] at ok
      simp [eof, ok.1, ok.2]
    · simp [valid, eof] at ok
      have := ih 8192 (len - n) ok.2
      rw [List.sum_cons]
      omega

-- Both strategies admit a complete trace for every length. Even a full
-- last read still requires an explicit zero result.
theorem possible (len cap : Nat) (positive : 0 < cap) :
    ∃ xs, valid cap len xs = true := by
  by_cases eof : len = 0
  · exact ⟨[0], by simp [valid, eof]⟩
  let n := min len cap
  have pos : n ≠ 0 := by unfold n; omega
  obtain ⟨ns, tail⟩ := possible (len - n) 8192 (by decide)
  exact ⟨n :: ns, by simp [valid, pos, tail, Nat.min_le_left, Nat.min_le_right, n]⟩
termination_by len
decreasing_by omega

theorem compare (len : Nat) (stock small : List Nat)
    (a : valid 8192 len stock) (b : valid 256 len small) :
    stock.sum = small.sum ∧ clearBytes 8192 stock = 8192 ∧
    clearBytes 256 small = (if len = 0 then 256 else 8448) := by
  refine ⟨(consumed _ _ _ a).trans (consumed _ _ _ b).symm, rfl, ?_⟩
  cases small with
  | nil => simp [valid] at b
  | cons n ns =>
    by_cases eof : n = 0
    · simp [valid, eof] at b
      simp [clearBytes, eof, b.1]
    · simp [valid, eof] at b
      have nz : len ≠ 0 := by omega
      simp [clearBytes, eof, nz]

end Drain

def main : IO Unit := do
  let input ← IO.getStdin
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let words := (line.split Char.isWhitespace).filter (fun s => !s.isEmpty)
    let some (cap :: len :: reads) := words.mapM String.toNat?
      | throw (IO.userError "expected capacity length reads... 0")
    unless (cap = 256 ∨ cap = 8192) ∧ Drain.valid cap len reads do
      throw (IO.userError "invalid drain trace")
    IO.println s!"{reads.sum} {Drain.clearBytes cap reads}"
