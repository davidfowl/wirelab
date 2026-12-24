import Pressure

namespace PressureCandidate

-- The example gives a ready worker to a waiting probe. It assumes a
-- spare slot and no dependency on the slow peer's application or lock.
def gate (_size _window : Nat) (s : Pressure.State) : Bool :=
  decide (0 < s.remaining)

theorem openGate : Pressure.Open gate := by
  intro size window remaining pending
  simp [gate, pending]

end PressureCandidate
