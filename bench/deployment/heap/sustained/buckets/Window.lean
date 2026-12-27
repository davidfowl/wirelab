import Std

namespace SmallRents

-- Project Ready.lean's idle lease protocol onto input capacity. One
-- reader, completed writes, no live split line, successful pool calls.
-- Zero capacity means no lease. A rent can exceed its request by any
-- extra bytes. A replacement rents first, then clears and returns the
-- old array. We model the resulting capacity, not pool internals or C#.
inductive Op where
  | release
  | read (filled extra : Nat)
  deriving DecidableEq

-- normal and rescue record which positive-size reads were attempted.
-- Idle retirement resets end before rescue, even after a cancelled read.
def plan (pos filled : Nat) (suspended normal rescue : Bool) (a b : Nat) : List Op :=
  if pos < filled then [] else
  (if suspended then [Op.release] else []) ++
  (if normal then [Op.read filled a] else []) ++
  (if rescue then [Op.read 0 b] else [])

theorem buffered {pos filled : Nat} (suffix : pos < filled) (s n r : Bool) (a b : Nat) :
    plan pos filled s n r a b = [] := by simp [plan, suffix]

theorem fullWait (old extra : Nat) :
    plan old old true true false extra 0 = [.release, .read old extra] := by simp [plan]

abbrev grow (cap filled : Nat) := 0 < cap ∧ filled = cap ∧ cap < 8192

def capacity (listener : Bool) (cap filled extra : Nat) :=
  if cap = 0 then (if listener then 512 else 8192) + extra
  else if grow cap filled then 8192 + extra else cap

theorem window (listener : Bool) (cap filled extra : Nat) (valid : cap = 0 ∨ 512 ≤ cap) :
    let c := capacity listener cap filled extra
    512 ≤ min c 8192 ∧ min c 8192 ≤ c ∧ min c 8192 ≤ 8192 := by
  simp only [capacity]
  repeat' first | split | omega

-- The old end cannot promote a fresh rent. Nor can a retry promote
-- any retained input, because end has been reset.
theorem fresh (old extra : Nat) : capacity true 0 old extra = 512 + extra := by rfl
theorem retry (cap extra : Nat) (held : cap ≠ 0) : capacity true cap 0 extra = cap := by
  simp [capacity, held, grow]
  omega

def promotions (listener : Bool) (cap : Nat) : List Op → Nat
  | [] => 0
  | .release :: rest => promotions listener 0 rest
  | .read filled extra :: rest =>
    (if grow cap filled then 1 else 0) +
      promotions listener (capacity listener cap filled extra) rest

-- Each release can restore one opportunity to grow. A full-size
-- retained array has none. This holds even for arbitrary read histories.
theorem bound (listener : Bool) (cap : Nat) (ops : List Op) :
    promotions listener cap ops ≤ ops.count .release + (if cap < 8192 then 1 else 0) := by
  induction ops generalizing cap with
  | nil => simp [promotions]
  | cons op rest ih =>
    cases op with
    | release =>
      have h := ih 0
      simp [promotions] at h ⊢
      omega
    | read filled extra =>
      have h := ih (capacity listener cap filled extra)
      simp [promotions, capacity, grow] at h ⊢
      by_cases z : cap = 0
      · cases listener <;> simp [z, grow] at h ⊢ <;>
        split at h <;> omega
      by_cases g : 0 < cap ∧ filled = cap ∧ cap < 8192
      · simp [z, g, g.2.2] at h ⊢
        split at h <;> omega
      · simpa [z, g] using h

theorem borrowed (ops : List Op) (cap : Nat) (large : cap = 0 ∨ 8192 ≤ cap) :
    promotions false cap ops = 0 := by
  induction ops generalizing cap with
  | nil => rfl
  | cons op rest ih =>
    cases op with
    | release => exact ih 0 (by decide)
    | read filled extra =>
      have skip : ¬grow cap filled := by unfold grow; omega
      simp [promotions, skip]
      apply ih
      simp [capacity, skip]
      split <;> omega

-- A 512-byte window fills, the next read promotes, and a suspended
-- wait starts another small lease even when the old window was full.
-- Counting at most one promotion per connection would be false.
example : promotions true 0
    ([.read 0 0, .read 512 0] ++ plan 8192 8192 true true false 0 0 ++ [.read 512 0]) = 2 := by
  decide

end SmallRents
