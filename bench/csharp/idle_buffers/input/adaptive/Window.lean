import Std

namespace AdaptiveInput

-- Successful pool rents only. Model Fill up to the next read. The
-- position and filled count come from the sole reader. No claim about
-- the compiled method, the transport or the sizes the pool will choose.
def window (capacity : Nat) := min capacity 8192

structure Fill where
  pos : Nat
  filled : Nat
  rented : Nat
  enough : 8192 ≤ rented

def promote (cap : Nat) (f : Fill) : Bool :=
  if f.pos < f.filled then false else decide (f.filled = cap ∧ f.filled < 8192)

def next (cap : Nat) (f : Fill) := if promote cap f then f.rented else cap

theorem fullConsumed (cap : Nat) (f : Fill) (small : cap < 8192)
    (full : f.filled = cap) (consumed : f.pos = f.filled) :
    promote cap f = true ∧ next cap f = f.rented := by
  simp [next, promote, consumed, full, small]

theorem safeWindow (cap : Nat) (initial : 512 ≤ cap) (f : Fill) :
    512 ≤ window (next cap f) ∧ window (next cap f) ≤ next cap f ∧
    window (next cap f) ≤ 8192 ∧ (promote cap f → window (next cap f) = 8192) := by
  have := f.enough
  unfold window next
  cases promote cap f <;> simp <;> omega

-- Count promotions over arbitrary calls. Even impossible position
-- histories cannot promote again once the window reaches its limit.
def count (cap : Nat) : List Fill → Nat
  | [] => 0
  | f :: tail => (promote cap f).toNat + count (next cap f) tail

theorem atMostOne (calls : List Fill) (cap : Nat) :
    count cap calls ≤ if cap < 8192 then 1 else 0 := by
  induction calls generalizing cap with
  | nil => simp [count]
  | cons f tail ih =>
    have bound := ih (next cap f)
    rw [count]
    by_cases h : promote cap f = true
    · have small : cap < 8192 := by
        simp [promote] at h
        omega
      simp [next, h, small, Nat.not_lt.mpr f.enough] at bound ⊢
      omega
    · simp [next, h] at bound ⊢
      exact bound

-- A returned array loses every unread byte. With the early return,
-- even a full small array can be holding part of the next request.
def retain (replace : Bool) (suffix : List UInt8) := if replace then [] else suffix

theorem noDrop (cap : Nat) (f : Fill) (suffix : List UInt8)
    (valid : f.pos + suffix.length = f.filled) :
    retain (promote cap f) suffix = suffix := by
  cases suffix with
  | nil => simp [retain]
  | cons b bs =>
    have unread : f.pos < f.filled := by simp at valid; omega
    simp [retain, promote, unread]

-- Moving replacement ahead of the unread guard drops a buffered 'G'.
example :
    let f : Fill := ⟨511, 512, 8192, by decide⟩
    511 + [71].length = f.filled ∧
    retain (decide (f.filled = 512 ∧ f.filled < 8192)) [71] ≠ [71] := by decide

end AdaptiveInput
