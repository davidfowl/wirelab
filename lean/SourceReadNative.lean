import SourceRead
import SourceReadInputs

namespace SourceReadNative
open SourceRead

-- Choose the reference result from the public cursor contract. Neither
-- the wire bytes nor a particular client's chunk size define that cursor.
def window : Window := fun chunked left cap =>
  if left = 0 then (if chunked then 1 else 0) else min left cap

theorem specification : Refines window := by
  intro c left cap _
  constructor
  · intro h; simp [window, h]
  · intro h; simp [window, Nat.ne_of_gt h]

-- All four translated postconditions matter. For a positive buffer the
-- conjunction must pin down the exact result, including both zero cases.
theorem rattle (c : Bool) (left cap result : Nat) (hc : 0 < cap) :
    sourceSpec c left cap result ↔ result = window c left cap := by
  cases c <;> simp [sourceSpec, window] <;> split <;> omega

-- Interpretation of the whole matched pre-optimization LLVM function.
-- bb_0 tests chunked, bb_2 tests zero and bb_4 returns the probe width.
-- bb_6 uses an unsigned comparison to select one of its two inputs.
def blood : Window := fun c left cap =>
  if c && left == 0 then bloodProbe else if left < cap then left else cap

theorem bloodExact : blood = window := by
  funext c left cap
  have probe : bloodProbe = 1 := by decide
  by_cases h : left = 0
  · cases c <;> simp [blood, window, probe, h]
  · simp [blood, window, h]
    split <;> omega

theorem bloodCursor {c : Bool} {cap left used sent : Nat} (hc : 0 < cap)
    (t : Trace blood c cap left used sent) :
    sent ≤ left ∧ (used = sent ∨ (c = true ∧ sent = left ∧ used = left + 1)) :=
  ownership (by rw [bloodExact]; exact specification) hc t

#print axioms specification
#print axioms rattle
#print axioms bloodExact
#print axioms bloodCursor
end SourceReadNative
