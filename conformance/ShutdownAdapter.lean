import Shutdown

namespace ShutdownCandidate
open Shutdown

-- This host stores an absolute deadline and a set of admitted exchanges.
structure State where
  now : Nat
  deadline : Nat
  held : Nat → Bool

def left (s : State) := s.deadline - s.now
def live (s : State) (i : Nat) := s.held i = true ∧ s.now < s.deadline

def step (s : State) : Event → State
  | .tick dt => { s with now := s.now + dt }
  | .retire i => { s with held := fun k => k != i && s.held k }
  | _ => s

theorem refines : Refines step left live := by
  constructor
  · intro s e
    cases e <;> simp [left, step, duration] <;> omega
  · intro s e i
    cases e <;> simp [live, left, step, duration, ne_comm, Nat.sub_pos_iff_lt] <;>
      (constructor <;> intro h <;> simp_all <;> omega)

end ShutdownCandidate
