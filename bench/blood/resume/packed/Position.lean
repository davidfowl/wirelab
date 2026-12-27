import Std

namespace Position

-- Nat arithmetic. Capacity proves the computation also fits an unsigned word.
def save (place start : Nat) := start * 65536 + place

def readPlace (word : Nat) := word % 65536
def readStart (word : Nat) := word / 65536

theorem capacity (place start : Nat) (hp : place < 2^16) (hs : start < 2^48) :
    save place start < 2^64 := by
  unfold save
  omega

theorem recover (place start : Nat) (hp : place < 2^16) :
    readPlace (save place start) = place ∧ readStart (save place start) = start := by
  unfold readPlace readStart save
  omega

-- If every resumed offset fits, a rewrite cannot change the connection's place.
theorem rewrite (place start next : Nat) (hp : place < 16384)
    (hs : start < 2^48) (hn : next < 2^48) :
    let word := save (readPlace (save place start)) next
    save place start < 2^64 ∧ word < 2^64 ∧ readPlace word = place ∧ readStart word = next := by
  have h : place < 2^16 := by omega
  dsimp only
  rw [(recover place start h).1]
  exact ⟨capacity place start h hs, capacity place next h hn, recover place next h⟩

end Position

def main : IO Unit := do
  for p in [0, 1, 255, 256, 16383, 65535] do
    for s in [0, 1, 8192, 65535, 65536, 2^48 - 1] do
      let w := Position.save p s
      IO.println s!"{p} {s} {w} {Position.readPlace w} {Position.readStart w}"
