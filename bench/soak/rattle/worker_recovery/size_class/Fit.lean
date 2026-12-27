import Std

namespace Fit

/- One successful, already validated offer. The decoder grants L slots
   (fixed length or chunked upper bound), with L ≤ 4 MiB. The runtime
   doubles an overflowing byte vector with minimum eight slots. Assume
   reserve_exact reports precisely the requested capacity. Short reads
   and parks can retain all offered slots but commit fewer bytes. -/

def step (L n c x : Nat) : Nat × Nat :=
  if x ≤ c - n then (c, 0)
  else if 129024 < c ∨ 258048 < n + x then (L, 1)
  else (max 8 (max (2 * c) (n + x)), 0)

inductive History (L : Nat) : Nat → Nat → Nat → Prop where
  | empty : L ≤ 4194304 → History L 0 0 0
  | read : History L n c k → x ≤ L - n → y ≤ x →
      History L (n+y) (step L n c x).1 (k + (step L n c x).2)

theorem bound (h : History L n c k) :
    n ≤ L ∧ n ≤ c ∧ L ≤ 4194304 ∧ k ≤ 1 ∧
    (k = 0 → c ≤ 258048) ∧ (k = 1 → c = L) := by
  induction h with
  | empty => omega
  | @read n c k x y _ offer took ih =>
    unfold step
    split
    · simp only
      omega
    · have hk : k = 0 := by omega
      subst k
      split <;> simp <;> omega

theorem oneClass (h : History L n c k) (large : 258048 < n) : c = L ∧ k = 1 := by
  have := bound h
  omega

-- At the boundary the normal doubling still fits the small class.
example : step 4194304 129024 129024 1 = (258048, 0) := by decide

-- A resize can precede a zero-byte park. Repeating that offer cannot
-- reserve again, although the decoded length has yet to move.
example : step 4194304 129025 129025 8192 = (4194304, 1) ∧
    step 4194304 129025 4194304 8192 = (4194304, 0) := by decide

-- A single byte under the same credit needs only the minimum.
example : step 4194304 0 0 1 = (8, 0) := by decide

-- Connect refund.patch to Refund.wave for a uniform 4 MiB charge.
-- The old value returned by fetch_add is the only observed balance.
def armed (total charge decoded : Nat) : Option Nat :=
  if charge = 4194304 ∧ decoded = charge then some (total - charge) else none

theorem finalRefund (total decoded prior : Nat) (enough : 4194304 ≤ total) :
    armed total 4194304 decoded = some prior ↔
    prior + 4194304 = total ∧ decoded = 4194304 := by
  unfold armed
  split <;> simp <;> omega

example : armed 33554432 4194304 1 = none := by decide

end Fit
