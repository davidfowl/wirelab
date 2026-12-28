import Std

-- Capacities in bytes of the leaf worker's EMPTY spares on return.
-- Buffers moved to a guest, active allocations and allocator overhead
-- are not part of this bound.
structure Caps where
  rx : Nat
  backup : Nat
  reply : Nat
  deriving DecidableEq

def keep (limit cap : Nat) := if cap ≤ limit then cap else 0

def finish (c : Caps) : Caps :=
  ⟨keep 16384 c.rx, keep 512 c.backup, keep 512 c.reply⟩

def retained (c : Caps) : Nat :=
  let r := finish c
  r.rx + r.backup + r.reply

theorem cutoff (limit cap : Nat) :
    keep limit cap ≤ limit ∧ (cap ≤ limit → keep limit cap = cap) ∧
    (cap > limit → keep limit cap = 0) := by
  unfold keep
  split <;> omega

theorem worker (c : Caps) : retained c ≤ 17408 := by
  have := (cutoff 16384 c.rx).1
  have := (cutoff 512 c.backup).1
  have := (cutoff 512 c.reply).1
  unfold retained finish
  dsimp
  omega

theorem allWorkers (cs : List Caps) :
    (cs.map retained).sum ≤ cs.length * 17408 := by
  induction cs with
  | nil => simp
  | cons c cs ih =>
    have := worker c
    simp only [List.map_cons, List.sum_cons, List.length_cons]
    omega

theorem eight (cs : List Caps) (n : cs.length = 8) :
    (cs.map retained).sum ≤ 139264 := by
  simpa [n] using allWorkers cs

-- The bound is tight for the capacity rule, independent of allocator policy.
example : ((List.replicate 8 (Caps.mk 16384 512 512)).map retained).sum = 139264 := by decide
example : finish ⟨16385,512,513⟩ = ⟨0,512,0⟩ := by decide
example : finish ⟨16384,513,512⟩ = ⟨16384,0,512⟩ := by decide
