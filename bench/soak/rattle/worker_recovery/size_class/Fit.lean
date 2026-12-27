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

  -- fixed.patch only. Actual input has exceeded a 64 KiB or larger
  -- vector on a declared body above the small class.
  | accepted : History L n c k → 258048 < L → 65536 ≤ c →
      c < n+x → n+x ≤ L → History L (n+x) L (k+1)

theorem bound (h : History L n c k) :
    n ≤ L ∧ n ≤ c ∧ L ≤ 4194304 ∧ k ≤ 1 ∧
    (k = 0 → c ≤ 258048) ∧ (k = 1 → c = L) := by
  induction h with
  | empty => omega
  | accepted => omega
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

-- For a large fixed body and a direct offer at most 64 KiB, an
-- overflowing offer after 64 KiB goes through fill_buf. On would-block
-- it cannot reach the accept callback. Any remaining direct resize
-- may retain smaller speculative slots but cannot reserve the charge.
def parkedFixed (L n c offer : Nat) : Nat × Nat :=
  if 65536 ≤ c ∧ c < n + offer then (c, 0) else step L n c offer

theorem noReserveOnPark (valid : n ≤ c) (window : offer ≤ 65536) :
    (parkedFixed L n c offer).2 = 0 := by
  unfold parkedFixed step
  split
  · rfl
  · split
    · rfl
    · split
      · omega
      · rfl

-- A still incomplete 1 MiB upload can nevertheless keep all its
-- slots as soon as the next byte overflows this capacity.
example : History 1048576 65537 1048576 1 := by
  have before : History 1048576 65536 65536 0 :=
    History.read (History.empty (by decide)) (x := 65536) (y := 65536)
      (by decide) (by decide)
  exact History.accepted before (x := 1) (by decide) (by decide) (by decide) (by decide)

-- During the overlapping schedule, one unfinished tiny grant excludes
-- selection by any full upload. The final tiny refund is unarmed.
theorem held (prior : Nat) (tinyOutstanding : prior + 2 * 4194304 ≤ 33554432) :
    armed 33554432 4194304 4194304 ≠ some prior := by
  unfold armed
  simp
  omega

end Fit
