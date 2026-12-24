import Outstanding
import RetryIL

namespace RetryPlan
open RetryIL

structure Window where
  first : Nat
  issued : Nat
  closingReply : Bool

-- An abandoned window contains just the requests actually sent.
-- A final response carrying close has already retired its own request.
def remaining (w : Window) (i : Nat) := w.first ≤ i ∧ i < w.issued

-- Recover in serial mode after the first loss. When a subsequent
-- connection ends with a completed closing reply it has no pending tail.
def serial : Bool → List Window → Prop
  | _, [] => True
  | retrying, w :: ws =>
    (retrying = true → w.closingReply = true → w.first = w.issued) ∧ serial true ws

-- Count permission to retry one particular identity across a trace.
-- Clean EOF at a fresh status boundary must cross the compiled check.
def permissions (i bound : Nat) : List Window → Nat
  | [] => 0
  | w :: ws =>
    if w.closingReply || isReplay w.first bound == some 0 then
      match preserve bound w.issued with
      | none => 0
      | some next =>
        (if w.first ≤ i ∧ i < w.issued then 1 else 0) + permissions i next ws
    else 0

theorem budget (i bound : Nat) (ws : List Window)
    (discipline : serial (decide (bound ≠ 0)) ws) :
    permissions i bound ws ≤ if i < bound then 0 else 1 := by
  induction ws generalizing bound with
  | nil => simp [permissions]
  | cons w ws ih =>
    obtain ⟨single,tail⟩ := discipline
    have later : serial (decide (max bound w.issued ≠ 0)) ws := by
      cases ws with
      | nil => trivial
      | cons w ws => exact ⟨fun _ => tail.1 rfl,tail.2⟩
    have recBound := ih _ later
    rw [permissions,check,keep]
    have admissible (h : w.closingReply = true ∨ ¬ w.first < bound) :
        bound ≤ w.first ∨ w.first = w.issued := by
      by_cases b : bound ≤ w.first
      · exact .inl b
      · exact .inr (single (by simp; omega) (h.resolve_right (by omega)))
    by_cases allowed : w.closingReply = true ∨ ¬ w.first < bound
    · have good := admissible allowed
      have cond : (w.closingReply || some (if w.first < bound then 1 else 0 : Nat) == some 0) = true := by
        rcases allowed with h|h <;> simp [h]
      rw [if_pos cond]
      dsimp only
      split at recBound <;> split <;> split <;> omega
    · have a : w.closingReply ≠ true := fun h => allowed (.inl h)
      have b : w.first < bound := by omega
      simp [a,b]

theorem once (i : Nat) (ws : List Window) (h : serial false ws) :
    permissions i 0 ws ≤ 1 := by simpa using budget i 0 ws h

-- Link the interval to the existing independent count of completed
-- final replies. An identity is an absolute position, not a method name.
theorem suffix {α : Type} (q : List α) (es : List Outstanding.Event)
    (base i : Nat) (close : Bool) :
    remaining ⟨base + (Outstanding.run q es).delivered.length,base + q.length,close⟩ i ↔
      base + Outstanding.finals es ≤ i ∧ i < base + q.length := by
  simp only [remaining,(Outstanding.ordered q es).1,List.length_take]
  omega

#print axioms once
#print axioms suffix
end RetryPlan
