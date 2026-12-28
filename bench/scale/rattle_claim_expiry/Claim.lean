import Std

namespace Claim

-- #370. Counts at room-lock boundaries. Pending includes the real held
-- waiter. Draining counts other staged sockets. A finishing worker may
-- carry one staging charge after its occupied slot has been reassigned.
structure Room where
  occupied : Nat
  pending : Nat
  draining : Nat
  borrowed : Bool

def charge (r : Room) : Nat := if r.borrowed then 1 else 0
def total (r : Room) : Nat := r.occupied + r.pending + r.draining + charge r
def bounded (r : Room) : Prop := r.pending + charge r ≤ 16 ∧ r.draining ≤ 16

def swap (r : Room) : Room := { r with pending := r.pending - 1, borrowed := true }
def lateReturn (r : Room) : Room := { r with borrowed := false }
def stage (r : Room) : Room := { r with pending := r.pending + 1 }

-- One occupied slot changes owners. The old owner and the promoted
-- waiter both remain charged until the old owner actually departs.
theorem swap_preserves (r : Room) (ok : bounded r)
    (free : r.borrowed = false) (held : 0 < r.pending) :
    bounded (swap r) ∧ (swap r).pending ≤ 15 ∧
    total (swap r) = total r ∧ (swap r).occupied = r.occupied := by
  simp [bounded, swap, total, charge, free] at *
  omega

-- Fresh arrivals cannot spend the detached worker's credit.
theorem stage_guard (r : Room) (ok : bounded r)
    (space : r.pending + charge r < 16) :
    bounded (stage r) ∧ total (stage r) = total r + 1 := by
  unfold bounded total at *
  simp only [stage, charge] at *
  omega

-- An arbitrarily late return must leave the transferred slot alone,
-- even if more waiters have joined under the guard.
theorem return_once (r : Room) (ok : bounded r) (sent : r.borrowed = true) :
    bounded (lateReturn r) ∧ total (lateReturn r) + 1 = total r ∧
    (lateReturn r).occupied = r.occupied ∧
    (lateReturn r).pending = r.pending ∧ (lateReturn r).draining = r.draining ∧
    lateReturn (lateReturn r) = lateReturn r := by
  simp [lateReturn, bounded, total, charge, sent] at *
  omega

theorem cap (r : Room) (limit : Nat) (ok : bounded r)
    (slots : r.occupied ≤ limit) : total r ≤ limit + 32 := by
  unfold bounded total at *
  omega

theorem old_guard_spends_credit : ¬ bounded (stage (swap ⟨512, 16, 0, false⟩)) := by
  simp [bounded, charge, swap, stage]

-- Milliseconds relative to claim installation. A never-returning
-- volunteer is none. Bound the next keeper visit and the response
-- from a different worker explicitly. No OS scheduling theorem.
def promotedAt (returned : Option Nat) (visitLag : Nat) : Nat :=
  match returned with
  | some delay => min delay (100 + visitLag)
  | none => 100 + visitLag

theorem prompt (returned : Option Nat) (before visitLag response : Nat)
    (budget : before + visitLag + response < 900) :
    before + promotedAt returned visitLag + response < 1000 := by
  cases returned <;> simp [promotedAt] <;> omega

theorem strict_boundary : promotedAt none 0 + 900 = 1000 := by decide

end Claim
