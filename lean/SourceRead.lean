import Std

namespace SourceRead

-- remaining and capacity are measured in bytes. A fixed upload stops
-- at the end of a borrowed prefix. Unknown length needs evidence of EOF.
abbrev Window := Bool → Nat → Nat → Nat

def Refines (window : Window) : Prop :=
  ∀ chunked left cap, 0 < cap →
    (left = 0 → window chunked left cap = if chunked then 1 else 0) ∧
    (0 < left → window chunked left cap = min left cap)

theorem bounds {w : Window} (ok : Refines w) (chunked : Bool) (left cap : Nat) (hc : 0 < cap) :
    w chunked left cap ≤ cap ∧
    (w chunked left cap = 0 ↔ chunked = false ∧ left = 0) := by
  obtain ⟨empty, more⟩ := ok chunked left cap hc
  by_cases h : left = 0
  · rw [empty h]
    cases chunked <;> simp [h] <;> omega
  · rw [more (by omega)]
    omega

-- Arbitrary successful source reads and at most one unsuccessful
-- over-limit read. No further reads after EOF, failure or overflow.
inductive Trace (w : Window) (chunked : Bool) (cap : Nat) : Nat → Nat → Nat → Prop where
  | halt (left) : Trace w chunked cap left 0 0
  | send {left n used sent} (positive : 0 < n) (fits : n ≤ left)
      (read : n ≤ w chunked left cap)
      (rest : Trace w chunked cap (left - n) used sent) :
      Trace w chunked cap left (n + used) (n + sent)
  | excess {left n} (over : left < n) (read : n ≤ w chunked left cap) :
      Trace w chunked cap left n 0

theorem ownership {w : Window} (ok : Refines w) {chunked : Bool} {cap left used sent : Nat}
    (hc : 0 < cap) (t : Trace w chunked cap left used sent) :
    sent ≤ left ∧ (used = sent ∨ (chunked = true ∧ sent = left ∧ used = left + 1)) := by
  induction t with
  | halt => omega
  | send h f r t ih =>
    rcases ih with ⟨bound, same | ⟨mode, full, extra⟩⟩
    · exact ⟨by omega, Or.inl (by omega)⟩
    · exact ⟨by omega, Or.inr ⟨mode, by omega, by omega⟩⟩
  | @excess left n over read =>
    obtain ⟨empty, more⟩ := ok chunked left cap hc
    by_cases h : left = 0
    · rw [empty h] at read
      cases chunked <;> simp_all <;> omega
    · rw [more (by omega)] at read
      omega

-- A weaker spec bounding the wire alone permits a two-byte probe.
def greedy : Window := fun chunked left cap =>
  if chunked && left == 0 then min 2 cap else min left cap

theorem sameWire : Trace greedy true 4 2 4 2 ∧ ¬Refines greedy := by
  constructor
  · exact .send (n := 2) (used := 2) (sent := 0) (by decide) (by decide) (by decide)
      (.excess (by decide) (by decide))
  · intro ok
    have wrong := (ok true 0 4 (by decide)).1 rfl
    exact (by decide : min 2 4 ≠ 1) wrong

#print axioms bounds
#print axioms ownership
#print axioms sameWire
end SourceRead
