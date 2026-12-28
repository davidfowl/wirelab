import Std

namespace Fanout

def offers (ready : Nat) := min 4 (ready / 8)
def inbox (room offset : Nat) := (room + offset) % 4

theorem bounded (ready : Nat) :
    offers ready ≤ 4 ∧ offers ready * 8 ≤ ready := by
  unfold offers
  omega

theorem distinct (room ready a b : Nat)
    (ha : a < offers ready) (hb : b < offers ready)
    (eq : inbox room a = inbox room b) : a = b := by
  have := (bounded ready).1
  unfold inbox at eq
  omega

theorem cover (room ready worker : Nat) (big : 32 ≤ ready) (valid : worker < 4) :
    ∃ offset < offers ready, inbox room offset = worker := by
  refine ⟨(worker + 4 - room % 4) % 4, ?_, ?_⟩
  · unfold offers
    omega
  · unfold inbox
    omega

end Fanout

def main : IO Unit := do
  for room in [:4] do
    for ready in [0, 7, 8, 15, 16, 23, 24, 31, 32, 128] do
      let count := Fanout.offers ready
      let boxes := (List.range count).map (Fanout.inbox room)
      IO.println (String.intercalate " " (([room, ready, count] ++ boxes).map toString))
