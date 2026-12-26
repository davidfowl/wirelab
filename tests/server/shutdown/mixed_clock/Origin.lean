import Std

namespace Origin

-- load_results.common_start. Nanoseconds, with 50,000 ns for display
-- rounding and one for conversion. A sample in [first,last] is compatible
-- with the reported elapsed time if the expanded ranges intersect.
def fits (start elapsed first last : Nat) : Prop :=
  first ≤ start + elapsed + 50001 ∧ start + elapsed ≤ last + 50001

-- If two displays are equal, the center start + elapsed must fall
-- inside both expanded windows. This bound needs no fairness assumption.
theorem copied (start elapsed a b c d : Nat)
    (earlier : fits start elapsed a b) (later : fits start elapsed c d) :
    c ≤ b + 100002 := by
  unfold fits at *
  omega

-- repeat_load.jsonl line 5. This is a possible origin for a changed
-- display, not a reconstructed timestamp. The two windows come from
-- the sampling calls on either side of each portable read.
theorem possibleCopy :
    let origin := 270912145441021 - 203400000
    fits origin 203400000 270912046482620 270912145391937 ∧
    fits origin 203400000 270912145490105 270912231795608 := by
  unfold fits
  omega

-- origin_load.jsonl line 1. Even without the new float observations,
-- the windows alone are too far apart for equal EOF displays.
theorem separated (start elapsed : Nat) :
    ¬ (fits start elapsed 67231903151119 67231943577834 ∧
       fits start elapsed 67231943708878 67231967086367) := by
  rintro ⟨h, k⟩
  have := copied _ _ _ _ _ _ h k
  omega

#print axioms copied
#print axioms possibleCopy
#print axioms separated
end Origin
