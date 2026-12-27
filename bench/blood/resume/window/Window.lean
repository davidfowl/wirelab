import Std

namespace Window

-- Zero denotes the direct path. On the scratch path the old length is
-- the full capacity, since no spare bytes remain.
def ask (spare used : Nat) : Nat :=
  if spare = 0 ∧ used ≥ 4096 then min used 8192 else 0

-- clear resets the logical length, without assuming any physical erase.
-- A successful receive overwrites the first n bytes and sets length to n.
def copy (old stale incoming : List UInt8) (n : Nat) : List UInt8 :=
  let storage := incoming.take n ++ stale.drop n
  old ++ storage.take n

theorem empty (old stale incoming) : copy old stale incoming 0 = old := by
  simp [copy]

-- The old prefix and exactly the newly received bytes are visible.
-- Reattaching the unread suffix reconstructs the stream for any prior user.
theorem exactCopy (old stale incoming : List UInt8) (n : Nat) (available : n ≤ incoming.length) :
    copy old stale incoming n = old ++ incoming.take n ∧
    copy old stale incoming n ++ incoming.drop n = old ++ incoming := by
  have len : (incoming.take n).length = n := by simp [Nat.min_eq_left available]
  have exact : copy old stale incoming n = old ++ incoming.take n := by
    dsimp only [copy]
    rw [List.take_left' len]
  exact ⟨exact, by rw [exact, List.append_assoc, List.take_append_drop]⟩

theorem room (old stale incoming : List UInt8) (spare n : Nat)
    (active : 0 < ask spare old.length) (bounded : n ≤ ask spare old.length)
    (available : n ≤ incoming.length) :
    spare = 0 ∧ old.length ≥ 4096 ∧
    (copy old stale incoming n).length ≤ 2 * old.length := by
  rw [(exactCopy old stale incoming n available).1, List.length_append, List.length_take]
  unfold ask at active bounded
  split at active
  · rename_i eligible
    rw [if_pos eligible] at bounded
    omega
  · omega

-- A worker reuses one window. Bound the largest requested size over any
-- number of full visits. Allocator rounding and metadata are outside this model.
theorem peak (caps : List Nat) (size : Nat) (prior : size ≤ 8192) :
    caps.foldl (fun held cap => max held (ask 0 cap)) size ≤ 8192 := by
  induction caps generalizing size with
  | nil => exact prior
  | cons cap caps ih =>
    apply ih
    dsimp only [ask]
    split <;> omega

end Window

def main : IO Unit := do
  for used in [0, 2048, 4095, 4096, 4097, 8191, 8192, 8193, 16384] do
    for spare in [0, 1, 8192] do
      IO.println s!"{spare} {used} {Window.ask spare used}"
